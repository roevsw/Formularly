//! End-to-end tests of the desktop launch flow with an in-process mock
//! service and a recording window opener.

use formularly_desktop::instance::{self, IpcRequest, IpcResponse, IpcServer};
use formularly_desktop::server::{self, ServerHandle, ServerLauncher, ServerSpec};
use formularly_desktop::settings::{self, Env, Platform};
use formularly_desktop::window::{OpenOutcome, RecordingOpener};
use formularly_desktop::{run, Context};
use serde_json::{json, Value};
use std::fs;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

struct MockHttp {
    port: u16,
    stop: Arc<AtomicBool>,
    join: Option<thread::JoinHandle<()>>,
    requests: Arc<Mutex<Vec<(String, Value)>>>,
}

impl MockHttp {
    fn start_on(port: u16) -> MockHttp {
        let listener = TcpListener::bind(("127.0.0.1", port)).expect("bind mock service");
        let port = listener.local_addr().unwrap().port();
        listener.set_nonblocking(true).unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        let stop_thread = stop.clone();
        let requests: Arc<Mutex<Vec<(String, Value)>>> = Arc::new(Mutex::new(Vec::new()));
        let requests_thread = requests.clone();
        let join = thread::spawn(move || {
            while !stop_thread.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((mut stream, _)) => {
                        // On macOS an accepted connection inherits the
                        // listener's non-blocking mode; read it blocking.
                        let _ = stream.set_nonblocking(false);
                        let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
                        let mut buffer = Vec::new();
                        let mut chunk = [0u8; 4096];
                        loop {
                            let n = match stream.read(&mut chunk) {
                                Ok(0) | Err(_) => break,
                                Ok(n) => n,
                            };
                            buffer.extend_from_slice(&chunk[..n]);
                            if let Some(head_end) = buffer.windows(4).position(|w| w == b"\r\n\r\n") {
                                let head = String::from_utf8_lossy(&buffer[..head_end]).to_string();
                                let length = head
                                    .lines()
                                    .find_map(|line| {
                                        let lower = line.to_ascii_lowercase();
                                        lower
                                            .strip_prefix("content-length:")
                                            .and_then(|v| v.trim().parse::<usize>().ok())
                                    })
                                    .unwrap_or(0);
                                if buffer.len() >= head_end + 4 + length {
                                    break;
                                }
                            }
                        }
                        let head_end = buffer.windows(4).position(|w| w == b"\r\n\r\n").unwrap_or(buffer.len());
                        let head = String::from_utf8_lossy(&buffer[..head_end]).to_string();
                        let first_line = head.lines().next().unwrap_or("").to_string();
                        let method = first_line.split_whitespace().next().unwrap_or("").to_string();
                        let path = first_line.split_whitespace().nth(1).unwrap_or("").to_string();
                        let body_bytes = if head_end + 4 <= buffer.len() { &buffer[head_end + 4..] } else { &[][..] };
                        let body: Value = serde_json::from_slice(body_bytes).unwrap_or(Value::Null);
                        let response_body = if method == "POST" && path.starts_with("/api/open/request") {
                            requests_thread.lock().unwrap().push((path.clone(), body));
                            json!({"ok": true, "token": "fq1.bW9jaw.c2ln", "url": "formularly://open?token=fq1.bW9jaw.c2ln"})
                                .to_string()
                        } else if path.starts_with("/api/health") {
                            json!({"ok": true, "name": "Formularly", "version": formularly_core::PRODUCT_VERSION}).to_string()
                        } else {
                            json!({"ok": false, "error": "not found"}).to_string()
                        };
                        let response = format!(
                            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                            response_body.len(),
                            response_body
                        );
                        let _ = stream.write_all(response.as_bytes());
                        let _ = stream.flush();
                    }
                    Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => thread::sleep(Duration::from_millis(5)),
                    Err(_) => break,
                }
            }
        });
        MockHttp { port, stop, join: Some(join), requests }
    }

    fn start() -> MockHttp {
        let port = server::find_free_port("127.0.0.1").unwrap();
        MockHttp::start_on(port)
    }

    fn url(&self) -> String {
        format!("http://127.0.0.1:{}/", self.port)
    }

    fn shutdown(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

impl Drop for MockHttp {
    fn drop(&mut self) {
        self.shutdown();
    }
}

struct TestLauncher {
    state: Arc<Mutex<LauncherState>>,
}

struct LauncherState {
    specs: Vec<ServerSpec>,
    running: Arc<AtomicBool>,
    requests: Arc<Mutex<Vec<(String, Value)>>>,
    port: u16,
    server: Option<MockHttp>,
}

struct TestHandle {
    running: Arc<AtomicBool>,
    server_stop: Arc<AtomicBool>,
}

impl ServerHandle for TestHandle {
    fn stop(&mut self) -> Result<(), String> {
        self.running.store(false, Ordering::SeqCst);
        self.server_stop.store(true, Ordering::SeqCst);
        Ok(())
    }

    fn is_running(&mut self) -> bool {
        self.running.load(Ordering::SeqCst)
    }
}

impl ServerLauncher for TestLauncher {
    fn launch(&self, spec: &ServerSpec) -> Result<Box<dyn ServerHandle>, String> {
        let mut state = self.state.lock().unwrap();
        state.specs.push(spec.clone());
        let mock = MockHttp::start_on(spec.port);
        state.port = mock.port;
        state.requests = mock.requests.clone();
        let server_stop = mock.stop.clone();
        state.server = Some(mock);
        state.running = Arc::new(AtomicBool::new(true));
        Ok(Box::new(TestHandle { running: state.running.clone(), server_stop }))
    }
}

impl TestLauncher {
    fn new() -> (Arc<TestLauncher>, Arc<Mutex<LauncherState>>) {
        let state = Arc::new(Mutex::new(LauncherState {
            specs: Vec::new(),
            running: Arc::new(AtomicBool::new(true)),
            requests: Arc::new(Mutex::new(Vec::new())),
            port: 0,
            server: None,
        }));
        (Arc::new(TestLauncher { state: state.clone() }), state)
    }
}

fn temp_root(tag: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("formularly-desktop-flow-{tag}-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir
}

fn env_for(root: &std::path::Path) -> Env {
    let mut env = Env::new();
    env.insert("FORMULARLY_CONFIG_DIR".into(), root.join("config").to_string_lossy().to_string());
    env.insert("FORMULARLY_RUNTIME_DIR".into(), root.join("run").to_string_lossy().to_string());
    env.insert("FORMULARLY_DATA_DIR".into(), root.join("data").to_string_lossy().to_string());
    env.insert("FORMULARLY_PROBE_TIMEOUT".into(), "0.4".into());
    env.insert("FORMULARLY_STARTUP_TIMEOUT".into(), "5".into());
    env
}

fn wait_until(timeout: Duration, mut check: impl FnMut() -> bool) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if check() {
            return true;
        }
        thread::sleep(Duration::from_millis(20));
    }
    check()
}

#[test]
fn check_reports_folders_mode_and_free_port() {
    let root = temp_root("check");
    let ctx = Context::new(
        env_for(&root),
        Platform::Linux,
        Arc::new(server::CommandLauncher),
        Arc::new(RecordingOpener::new(OpenOutcome::Failed)),
    );
    let mut out = Vec::new();
    let mut err = Vec::new();
    let code = run(&["--check".to_string(), "--port".to_string(), "0".to_string()], &ctx, &mut out, &mut err);
    let text = String::from_utf8(out).unwrap();
    assert_eq!(code, 0, "{text} {:?}", String::from_utf8_lossy(&err));
    assert!(text.starts_with(&format!("Formularly {}\n", formularly_core::PRODUCT_VERSION)));
    assert!(text.contains(&format!("Config folder:  {}", root.join("config").display())));
    assert!(text.contains(&format!("Runtime folder: {}", root.join("run").display())));
    assert!(text.contains("Open mode:      panel"));
    assert!(text.contains("Instance:       not running"));
    assert!(text.contains("Port:           any free port (--port 0)"));
    assert!(text.contains("Ready."));
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn check_uses_the_saved_opening_mode_and_reports_a_taken_explicit_port() {
    let root = temp_root("check-taken");
    let env = env_for(&root);
    let config_dir = settings::config_dir(&env, Platform::Linux);
    fs::create_dir_all(&config_dir).unwrap();
    fs::write(config_dir.join("settings.json"), r#"{"openMode":"window"}"#).unwrap();
    let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
    let port = listener.local_addr().unwrap().port();

    let ctx = Context::new(
        env.clone(),
        Platform::Linux,
        Arc::new(server::CommandLauncher),
        Arc::new(RecordingOpener::new(OpenOutcome::Failed)),
    );
    let mut out = Vec::new();
    let mut err = Vec::new();
    let args = vec!["--check".to_string(), "--port".to_string(), port.to_string()];
    let code = run(&args, &ctx, &mut out, &mut err);
    let text = String::from_utf8(out).unwrap();
    assert_eq!(code, 1, "{text}");
    assert!(text.contains("Open mode:      window"));
    assert!(text.contains(&format!("Port {port}:    in use by another program")));
    assert!(text.contains("Cannot start: choose a different port with --port."));
    drop(listener);
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn dry_run_prints_the_plan_without_starting_anything() {
    let root = temp_root("dry");
    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::App { program: "chrome".into() }));
    let ctx = Context::new(env_for(&root), Platform::Linux, launcher, opener.clone());
    let mut out = Vec::new();
    let mut err = Vec::new();
    let args = vec![
        "--dry-run".to_string(),
        "--port".to_string(),
        "0".to_string(),
        "--no-browser".to_string(),
        "formularly://open?token=fq1.bW9jaw.c2ln".to_string(),
    ];
    let code = run(&args, &ctx, &mut out, &mut err);
    let text = String::from_utf8(out).unwrap();
    assert_eq!(code, 0);
    assert!(text.contains("Would start: "), "{text}");
    assert!(text.contains("serve --host 127.0.0.1 --port "), "{text}");
    assert!(text.contains("Would listen on: http://127.0.0.1:"), "{text}");
    assert!(text.contains("#open=fq1.bW9jaw.c2ln"), "{text}");
    assert!(state.lock().unwrap().specs.is_empty());
    assert!(opener.calls().is_empty());
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn missing_window_program_stops_the_service_and_returns_one() {
    let root = temp_root("missing-window");
    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::Error {
        message: "WebKitGTK is missing".into(),
    }));
    let ctx = Context::new(env_for(&root), Platform::Linux, launcher, opener.clone());
    let mut out = Vec::new();
    let mut err = Vec::new();
    let code = run(&["--port".to_string(), "0".to_string()], &ctx, &mut out, &mut err);
    let err = String::from_utf8(err).unwrap();
    assert_eq!(code, 1, "out={} err={err}", String::from_utf8_lossy(&out));
    assert!(err.contains("WebKitGTK is missing"), "{err}");
    assert!(!state.lock().unwrap().running.load(Ordering::SeqCst), "the started service must stop");
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn starts_a_service_writes_the_record_opens_a_window_and_forwards_links() {
    let root = temp_root("start");
    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::App { program: "chromium".into() }));
    let ctx = Context::new(env_for(&root), Platform::Linux, launcher, opener.clone());
    let args = vec!["--port".to_string(), "0".to_string()];
    let handle = thread::spawn(move || {
        let mut out = Vec::new();
        let mut err = Vec::new();
        let code = run(&args, &ctx, &mut out, &mut err);
        (code, String::from_utf8_lossy(&out).to_string(), String::from_utf8_lossy(&err).to_string())
    });

    let env = env_for(&root);
    let instance_file = instance::instance_path(&env, Platform::Linux);
    assert!(wait_until(Duration::from_secs(5), || instance_file.exists()), "instance record was not written");
    assert!(wait_until(Duration::from_secs(5), || !opener.calls().is_empty()), "no window was opened");
    let calls = opener.calls();
    assert_eq!(calls.len(), 1);
    assert!(!calls[0].1, "app window expected");
    assert!(calls[0].0.starts_with("http://127.0.0.1:"), "{}", calls[0].0);

    let record = instance::read_record(&instance_file).unwrap().unwrap();
    assert_eq!(record.app_version, formularly_core::PRODUCT_VERSION);
    assert!(record.url.starts_with("http://127.0.0.1:"));
    assert_eq!(state.lock().unwrap().specs.len(), 1);
    assert_eq!(state.lock().unwrap().specs[0].args[0], "serve");

    // A second launch hands the link to the running window over IPC.
    let outcome = instance::send_open(
        &instance_file,
        "formularly://open?token=fq1.bW9jaw.c2ln",
        None,
        Duration::from_secs(3),
    )
    .unwrap();
    match outcome {
        instance::ForwardOutcome::Forwarded(response) => {
            assert!(response.ok, "{response:?}");
            assert_eq!(response.opened.as_deref(), Some("app"));
            assert!(response.url.unwrap().ends_with("#open=fq1.bW9jaw.c2ln"));
        }
        other => panic!("expected forwarded request, got {other:?}"),
    }
    assert!(wait_until(Duration::from_secs(3), || opener.calls().len() == 2));
    assert!(opener.calls()[1].0.ends_with("#open=fq1.bW9jaw.c2ln"));

    // Stop the simulated service; the shell stops and removes its record.
    state.lock().unwrap().running.store(false, Ordering::SeqCst);
    let (code, out, err) = handle.join().unwrap();
    assert_eq!(code, 1, "out={out} err={err}");
    assert!(out.contains("is running at http://127.0.0.1:"), "{out}");
    assert!(err.contains("the local server stopped unexpectedly."), "{err}");
    assert!(!instance_file.exists(), "instance record must be removed on exit");
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn opens_an_equation_file_through_the_open_request_api() {
    let root = temp_root("eqe");
    let env = env_for(&root);
    let config_dir = settings::config_dir(&env, Platform::Linux);
    fs::create_dir_all(&config_dir).unwrap();
    fs::write(config_dir.join("settings.json"), r#"{"openMode":"window"}"#).unwrap();
    let equation_file = root.join("sample.eqe");
    fs::write(
        &equation_file,
        r#"{"ast":{"type":"math","children":[]},"latex":"\\frac{1}{2}","title":"Half"}"#,
    )
    .unwrap();

    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::Browser { program: "xdg-open".into() }));
    let ctx = Context::new(env.clone(), Platform::Linux, launcher, opener.clone());
    let args = vec!["--port".to_string(), "0".to_string(), equation_file.to_string_lossy().to_string()];
    let handle = thread::spawn(move || {
        let mut out = Vec::new();
        let mut err = Vec::new();
        let code = run(&args, &ctx, &mut out, &mut err);
        (code, String::from_utf8_lossy(&out).to_string(), String::from_utf8_lossy(&err).to_string())
    });

    assert!(wait_until(Duration::from_secs(5), || !opener.calls().is_empty()), "window was not opened");
    let url = opener.calls()[0].0.clone();
    assert!(url.ends_with("#open=fq1.bW9jaw.c2ln"), "{url}");
    let requests = state.lock().unwrap().requests.clone();
    let recorded = requests.lock().unwrap().clone();
    assert_eq!(recorded.len(), 1);
    assert_eq!(recorded[0].0, "/api/open/request");
    let payload = &recorded[0].1;
    assert_eq!(payload["payload"]["title"], json!("Half"));
    assert_eq!(payload["payload"]["latex"], json!("\\frac{1}{2}"));
    assert_eq!(payload["payload"]["ast"]["type"], json!("math"));
    assert!(payload.get("mode").is_none(), "file opens let the service apply the saved opening mode");
    assert_eq!(payload["host"], json!("app"));
    assert_eq!(payload["source"], json!("desktop"));
    assert!(payload["equationId"].as_str().unwrap().starts_with("eq_"));

    state.lock().unwrap().running.store(false, Ordering::SeqCst);
    let _ = handle.join().unwrap();
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn forwards_an_open_url_to_a_running_window_and_exits() {
    let root = temp_root("forward");
    let env = env_for(&root);
    let runtime_dir = settings::runtime_dir(&env, Platform::Linux);
    fs::create_dir_all(&runtime_dir).unwrap();
    let received: Arc<Mutex<Vec<IpcRequest>>> = Arc::new(Mutex::new(Vec::new()));
    let received_handler = received.clone();
    let secret = instance::new_secret().unwrap();
    let server = IpcServer::start(secret.clone(), move |request| {
        received_handler.lock().unwrap().push(request);
        IpcResponse {
            ok: true,
            url: Some("http://127.0.0.1:9000/#open=fq1.bW9jaw.c2ln".into()),
            opened: Some("app".into()),
            error: None,
        }
    })
    .unwrap();
    let record = instance::InstanceRecord::new(
        server.port(),
        "http://127.0.0.1:9000/".into(),
        secret,
        formularly_core::PRODUCT_VERSION.into(),
    );
    let instance_file = instance::instance_path(&env, Platform::Linux);
    instance::write_record(&instance_file, &record).unwrap();

    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::App { program: "chromium".into() }));
    let ctx = Context::new(env.clone(), Platform::Linux, launcher, opener.clone());
    let mut out = Vec::new();
    let mut err = Vec::new();
    let args = vec!["--open-url".to_string(), "formularly://open?token=fq1.bW9jaw.c2ln".to_string()];
    let code = run(&args, &ctx, &mut out, &mut err);
    let text = String::from_utf8(out).unwrap();
    assert_eq!(code, 0, "{text} {:?}", String::from_utf8_lossy(&err));
    assert!(text.contains("Opened in an app window."), "{text}");
    assert!(state.lock().unwrap().specs.is_empty(), "no service may be started");
    assert!(opener.calls().is_empty(), "the running window opens the link, not this process");
    let requests = received.lock().unwrap().clone();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0].action, "open");
    assert_eq!(requests[0].arg.as_deref(), Some("formularly://open?token=fq1.bW9jaw.c2ln"));
    assert_eq!(requests[0].browser, Some(false));
    drop(server);
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn reuses_a_running_formularly_service_found_by_port() {
    let root = temp_root("reuse");
    let mock = MockHttp::start();
    let port = mock.port;
    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::Browser { program: "xdg-open".into() }));
    let ctx = Context::new(env_for(&root), Platform::Linux, launcher, opener.clone());
    let mut out = Vec::new();
    let mut err = Vec::new();
    let args = vec!["--port".to_string(), port.to_string()];
    let code = run(&args, &ctx, &mut out, &mut err);
    let text = String::from_utf8(out).unwrap();
    assert_eq!(code, 0, "{text} {:?}", String::from_utf8_lossy(&err));
    assert!(text.contains(&format!("is already running at http://127.0.0.1:{port}/")), "{text}");
    assert!(text.contains("Opened in your default browser."), "{text}");
    assert_eq!(opener.calls(), vec![(mock.url(), false)]);
    assert!(state.lock().unwrap().specs.is_empty());
    drop(mock);
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn explicit_port_in_use_by_another_program_is_reported_without_hanging() {
    let root = temp_root("port");
    let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    let (launcher, state) = TestLauncher::new();
    let ctx = Context::new(
        env_for(&root),
        Platform::Linux,
        launcher,
        Arc::new(RecordingOpener::new(OpenOutcome::Failed)),
    );
    let mut out = Vec::new();
    let mut err = Vec::new();
    let started = Instant::now();
    let args = vec!["--port".to_string(), port.to_string(), "--no-browser".to_string()];
    let code = run(&args, &ctx, &mut out, &mut err);
    let text = String::from_utf8(err).unwrap();
    assert_eq!(code, 1);
    assert!(
        text.contains(&format!("Port {port} is already in use. Choose a different port with --port.")),
        "{text}"
    );
    assert!(started.elapsed() < Duration::from_secs(3));
    assert!(state.lock().unwrap().specs.is_empty());
    drop(listener);
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn binary_prints_version_help_and_usage_errors() {
    let exe = env!("CARGO_BIN_EXE_formularly-desktop");
    let version = Command::new(exe).arg("--version").output().unwrap();
    assert!(version.status.success());
    assert_eq!(
        String::from_utf8_lossy(&version.stdout).trim(),
        format!("Formularly {}", formularly_core::PRODUCT_VERSION)
    );

    let help = Command::new(exe).arg("--help").output().unwrap();
    assert!(help.status.success());
    let help_text = String::from_utf8_lossy(&help.stdout);
    assert!(help_text.contains("--open-file"));
    assert!(help_text.contains("--dry-run"));

    let bad = Command::new(exe).arg("--bogus").output().unwrap();
    assert_eq!(bad.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("unrecognized option '--bogus'"));

    let root = temp_root("binary");
    let env = env_for(&root);
    let check = Command::new(exe)
        .args(["--check", "--port", "0"])
        .env("FORMULARLY_CONFIG_DIR", env["FORMULARLY_CONFIG_DIR"].clone())
        .env("FORMULARLY_RUNTIME_DIR", env["FORMULARLY_RUNTIME_DIR"].clone())
        .env("FORMULARLY_DATA_DIR", env["FORMULARLY_DATA_DIR"].clone())
        .output()
        .unwrap();
    assert!(check.status.success(), "{}", String::from_utf8_lossy(&check.stderr));
    assert!(String::from_utf8_lossy(&check.stdout).contains("Ready."));

    let dry = Command::new(exe)
        .args(["--dry-run", "--port", "0", "--no-browser"])
        .env("FORMULARLY_CONFIG_DIR", env["FORMULARLY_CONFIG_DIR"].clone())
        .env("FORMULARLY_RUNTIME_DIR", env["FORMULARLY_RUNTIME_DIR"].clone())
        .env("FORMULARLY_DATA_DIR", env["FORMULARLY_DATA_DIR"].clone())
        .output()
        .unwrap();
    assert!(dry.status.success(), "{}", String::from_utf8_lossy(&dry.stderr));
    let dry_text = String::from_utf8_lossy(&dry.stdout);
    assert!(dry_text.contains("Would start: "), "{dry_text}");
    assert!(dry_text.contains("serve --host 127.0.0.1 --port "), "{dry_text}");
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn stale_instance_record_is_replaced_by_a_new_launch() {
    let root = temp_root("stale");
    let env = env_for(&root);
    let runtime_dir = settings::runtime_dir(&env, Platform::Linux);
    fs::create_dir_all(&runtime_dir).unwrap();
    let instance_file = instance::instance_path(&env, Platform::Linux);
    let dead = instance::InstanceRecord::new(
        1,
        "http://127.0.0.1:1/".into(),
        instance::new_secret().unwrap(),
        formularly_core::PRODUCT_VERSION.into(),
    );
    instance::write_record(&instance_file, &dead).unwrap();

    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::App { program: "chromium".into() }));
    let ctx = Context::new(env.clone(), Platform::Linux, launcher, opener.clone());
    let args = vec!["--port".to_string(), "0".to_string(), "--no-browser".to_string()];
    let handle = thread::spawn(move || {
        let mut out = Vec::new();
        let mut err = Vec::new();
        let code = run(&args, &ctx, &mut out, &mut err);
        (code, String::from_utf8_lossy(&out).to_string(), String::from_utf8_lossy(&err).to_string())
    });
    assert!(wait_until(Duration::from_secs(5), || {
        instance::read_record(&instance_file).ok().flatten().map(|r| r.port != 1).unwrap_or(false)
    }));
    let record = instance::read_record(&instance_file).unwrap().unwrap();
    assert_ne!(record.port, 1);
    state.lock().unwrap().running.store(false, Ordering::SeqCst);
    let _ = handle.join().unwrap();
    assert!(!instance_file.exists());
    let _ = fs::remove_dir_all(&root);
}

#[cfg(unix)]
#[test]
fn real_binary_supervises_the_service_and_stops_on_sigterm() {
    use std::process::Stdio;

    let exe = env!("CARGO_BIN_EXE_formularly-desktop");
    let file_name = if cfg!(windows) { "mock_formularly.exe" } else { "mock_formularly" };
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(target) = std::env::var("CARGO_TARGET_DIR") {
        candidates.push(PathBuf::from(target).join("debug").join("examples").join(file_name));
    }
    if let Ok(test_exe) = std::env::current_exe() {
        let mut dir = test_exe.parent().map(|p| p.to_path_buf()).unwrap_or_default();
        loop {
            candidates.push(dir.join("examples").join(file_name));
            if !dir.pop() {
                break;
            }
        }
    }
    let mock = candidates
        .iter()
        .find(|candidate| candidate.is_file())
        .cloned()
        .unwrap_or_else(|| panic!("the example service should be built; looked in {candidates:?}"));

    let root = temp_root("real");
    let env = env_for(&root);
    let child = Command::new(exe)
        .args(["--port", "0", "--no-browser", "--server-bin", mock.to_str().unwrap()])
        .env("FORMULARLY_CONFIG_DIR", &env["FORMULARLY_CONFIG_DIR"])
        .env("FORMULARLY_RUNTIME_DIR", &env["FORMULARLY_RUNTIME_DIR"])
        .env("FORMULARLY_DATA_DIR", &env["FORMULARLY_DATA_DIR"])
        .env("FORMULARLY_PROBE_TIMEOUT", "0.4")
        .env("FORMULARLY_STARTUP_TIMEOUT", "10")
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    let instance_file = instance::instance_path(&env, Platform::Linux);
    assert!(
        wait_until(Duration::from_secs(15), || instance::read_record(&instance_file).ok().flatten().is_some()),
        "the shell did not write its instance record"
    );
    let record = instance::read_record(&instance_file).unwrap().unwrap();
    assert!(
        wait_until(Duration::from_secs(5), || server::probe_health(&record.url, Duration::from_millis(200)).is_some()),
        "the mock service did not answer /api/health"
    );

    let signal = Command::new("kill")
        .arg("-TERM")
        .arg(child.id().to_string())
        .status()
        .unwrap();
    assert!(signal.success());

    assert!(
        wait_until(Duration::from_secs(10), || !instance_file.exists()),
        "the shell did not remove its instance record after SIGTERM"
    );
    let output = child.wait_with_output().unwrap();
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(output.status.success(), "stdout={stdout} stderr={stderr}");
    assert!(stdout.contains(&format!("Formularly {} is running at", formularly_core::PRODUCT_VERSION)), "{stdout}");
    assert!(stdout.contains("Stopped."), "{stdout}");
    assert!(
        wait_until(Duration::from_secs(5), || server::probe_health(&record.url, Duration::from_millis(150)).is_none()),
        "the mock service should be stopped with the shell"
    );
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn invalid_settings_file_stops_with_a_clear_error() {
    let root = temp_root("bad-settings");
    let env = env_for(&root);
    let config_dir = settings::config_dir(&env, Platform::Linux);
    fs::create_dir_all(&config_dir).unwrap();
    fs::write(config_dir.join("settings.json"), "{not json").unwrap();
    let ctx = Context::new(
        env,
        Platform::Linux,
        Arc::new(server::CommandLauncher),
        Arc::new(RecordingOpener::new(OpenOutcome::Failed)),
    );
    let mut out = Vec::new();
    let mut err = Vec::new();
    let code = run(&["--check".to_string()], &ctx, &mut out, &mut err);
    assert_eq!(code, 1);
    let text = String::from_utf8(err).unwrap();
    assert!(text.contains("Settings file is not valid JSON:"), "{text}");
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn new_instance_skips_the_instance_record_and_ipc() {
    let root = temp_root("new-instance");
    let env = env_for(&root);
    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::Failed));
    let ctx = Context::new(env.clone(), Platform::Linux, launcher, opener);
    let args = vec!["--new-instance".to_string(), "--port".to_string(), "0".to_string(), "--no-browser".to_string()];
    // The shell's output is read while it runs: it is stopped only after it
    // reported where it runs (stopping earlier ends it before that line).
    struct Shared(Arc<Mutex<Vec<u8>>>);
    impl std::io::Write for Shared {
        fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
            self.0.lock().unwrap().extend_from_slice(bytes);
            Ok(bytes.len())
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }
    let printed = Arc::new(Mutex::new(Vec::new()));
    let printed_by_shell = printed.clone();
    let handle = thread::spawn(move || {
        let mut out = Shared(printed_by_shell.clone());
        let mut err = Vec::new();
        let code = run(&args, &ctx, &mut out, &mut err);
        (code, String::from_utf8_lossy(&printed_by_shell.lock().unwrap()).to_string())
    });
    assert!(wait_until(Duration::from_secs(5), || !state.lock().unwrap().specs.is_empty()));
    let instance_file = instance::instance_path(&env, Platform::Linux);
    assert!(!instance_file.exists(), "a second instance must not replace the primary record");
    assert!(wait_until(Duration::from_secs(10), || {
        String::from_utf8_lossy(&printed.lock().unwrap()).contains("is running at")
    }));
    state.lock().unwrap().running.store(false, Ordering::SeqCst);
    let (_code, out) = handle.join().unwrap();
    assert!(out.contains("is running at http://127.0.0.1:"), "{out}");
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn dry_run_plans_a_focus_window() {
    let root = temp_root("dry-focus");
    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::Failed));
    let ctx = Context::new(env_for(&root), Platform::Linux, launcher, opener.clone());
    let mut out = Vec::new();
    let mut err = Vec::new();
    let args = vec![
        "--dry-run".to_string(),
        "--port".to_string(),
        "0".to_string(),
        "--no-browser".to_string(),
        "--focus".to_string(),
        "calculator".to_string(),
        "--focus-window".to_string(),
        "w1".to_string(),
    ];
    let code = run(&args, &ctx, &mut out, &mut err);
    let text = String::from_utf8(out).unwrap();
    assert_eq!(code, 0, "{text} {:?}", String::from_utf8_lossy(&err));
    assert!(text.contains("Would open focus: http://127.0.0.1:"), "{text}");
    assert!(text.contains("/?focus=calculator&win=w1"), "{text}");
    assert!(state.lock().unwrap().specs.is_empty());
    assert!(opener.calls().is_empty());
    assert!(opener.focus_calls().is_empty());
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn starts_a_service_with_a_focus_window_and_forwards_focus_requests() {
    let root = temp_root("focus-start");
    let env = env_for(&root);
    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::App { program: "formularly-window".into() }));
    let ctx = Context::new(env.clone(), Platform::Linux, launcher, opener.clone());
    let args = vec![
        "--port".to_string(),
        "0".to_string(),
        "--focus".to_string(),
        "calculator".to_string(),
        "--focus-window".to_string(),
        "calc-1".to_string(),
    ];
    let handle = thread::spawn(move || {
        let mut out = Vec::new();
        let mut err = Vec::new();
        let code = run(&args, &ctx, &mut out, &mut err);
        (code, String::from_utf8_lossy(&out).to_string(), String::from_utf8_lossy(&err).to_string())
    });

    let instance_file = instance::instance_path(&env, Platform::Linux);
    assert!(wait_until(Duration::from_secs(5), || instance_file.exists()), "instance record was not written");
    assert!(
        wait_until(Duration::from_secs(5), || !opener.calls().is_empty() && !opener.focus_calls().is_empty()),
        "the main window and the focus window were not requested"
    );
    let record = instance::read_record(&instance_file).unwrap().unwrap();
    assert_eq!(opener.calls().len(), 1);
    assert_eq!(opener.calls()[0].0, record.url);
    let focus = opener.focus_calls();
    assert_eq!(focus.len(), 1);
    assert_eq!(focus[0].0, format!("{}?focus=calculator&win=calc-1", record.url));
    assert_eq!(focus[0].1, "calculator");
    assert!(!focus[0].2, "the focus window uses the native window host by default");
    assert_eq!(
        state.lock().unwrap().specs[0].desktop_channel.as_deref(),
        Some(instance_file.as_path()),
        "the service receives the desktop channel for focus-window requests"
    );

    // Another launch asks the running shell for a second focus window.
    let outcome = instance::send_focus(&instance_file, "periodic", Some("per-1"), None, Duration::from_secs(3)).unwrap();
    match outcome {
        instance::ForwardOutcome::Forwarded(response) => {
            assert!(response.ok, "{response:?}");
            assert_eq!(response.opened.as_deref(), Some("app"));
            assert_eq!(response.url.as_deref(), Some(format!("{}?focus=periodic&win=per-1", record.url).as_str()));
        }
        other => panic!("expected forwarded request, got {other:?}"),
    }
    assert!(wait_until(Duration::from_secs(3), || opener.focus_calls().len() == 2));
    assert_eq!(opener.focus_calls()[1].1, "periodic");

    // An unknown tool over the channel is refused with a clear message.
    let response = instance::forward_request(
        &record,
        &IpcRequest {
            action: "focus".into(),
            arg: Some("catalog".into()),
            window: None,
            browser: None,
        },
        Duration::from_secs(3),
    )
    .unwrap();
    assert!(!response.ok);
    assert!(response.error.unwrap().contains("Unknown tool 'catalog'"));
    assert_eq!(opener.focus_calls().len(), 2, "no window may open for an unknown tool");

    state.lock().unwrap().running.store(false, Ordering::SeqCst);
    let (code, out, err) = handle.join().unwrap();
    assert_eq!(code, 1, "out={out} err={err}");
    assert!(out.contains("is running at http://127.0.0.1:"), "{out}");
    assert!(!instance_file.exists(), "instance record must be removed on exit");
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn forwards_a_focus_request_to_the_running_shell_and_exits() {
    let root = temp_root("focus-forward");
    let env = env_for(&root);
    let runtime_dir = settings::runtime_dir(&env, Platform::Linux);
    fs::create_dir_all(&runtime_dir).unwrap();
    let received: Arc<Mutex<Vec<IpcRequest>>> = Arc::new(Mutex::new(Vec::new()));
    let received_handler = received.clone();
    let secret = instance::new_secret().unwrap();
    let server = IpcServer::start(secret.clone(), move |request| {
        received_handler.lock().unwrap().push(request);
        IpcResponse {
            ok: true,
            url: Some("http://127.0.0.1:9000/?focus=graph&win=g1".into()),
            opened: Some("app".into()),
            error: None,
        }
    })
    .unwrap();
    let record = instance::InstanceRecord::new(
        server.port(),
        "http://127.0.0.1:9000/".into(),
        secret,
        formularly_core::PRODUCT_VERSION.into(),
    );
    let instance_file = instance::instance_path(&env, Platform::Linux);
    instance::write_record(&instance_file, &record).unwrap();

    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::App { program: "formularly-window".into() }));
    let ctx = Context::new(env.clone(), Platform::Linux, launcher, opener.clone());
    let mut out = Vec::new();
    let mut err = Vec::new();
    let args = vec![
        "--focus".to_string(),
        "graph".to_string(),
        "--focus-window".to_string(),
        "g1".to_string(),
    ];
    let code = run(&args, &ctx, &mut out, &mut err);
    let text = String::from_utf8(out).unwrap();
    assert_eq!(code, 0, "{text} {:?}", String::from_utf8_lossy(&err));
    assert!(text.contains("Opened in an app window."), "{text}");
    assert!(state.lock().unwrap().specs.is_empty(), "no service may be started");
    assert!(opener.calls().is_empty());
    assert!(opener.focus_calls().is_empty(), "the running shell opens the focus window, not this process");
    let requests = received.lock().unwrap().clone();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0].action, "focus");
    assert_eq!(requests[0].arg.as_deref(), Some("graph"));
    assert_eq!(requests[0].window.as_deref(), Some("g1"));
    assert_eq!(requests[0].browser, Some(false));
    drop(server);
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn reuses_a_running_service_and_opens_a_focus_window_directly() {
    let root = temp_root("focus-reuse");
    let mock = MockHttp::start();
    let port = mock.port;
    let (launcher, state) = TestLauncher::new();
    let opener = Arc::new(RecordingOpener::new(OpenOutcome::App { program: "formularly-window".into() }));
    let ctx = Context::new(env_for(&root), Platform::Linux, launcher, opener.clone());
    let mut out = Vec::new();
    let mut err = Vec::new();
    let args = vec!["--port".to_string(), port.to_string(), "--focus".to_string(), "solve".to_string()];
    let code = run(&args, &ctx, &mut out, &mut err);
    let text = String::from_utf8(out).unwrap();
    assert_eq!(code, 0, "{text} {:?}", String::from_utf8_lossy(&err));
    assert_eq!(opener.calls(), vec![(mock.url(), false)]);
    assert_eq!(
        opener.focus_calls(),
        vec![(format!("{}?focus=solve", mock.url()), "solve".to_string(), false)]
    );
    assert!(state.lock().unwrap().specs.is_empty());
    drop(mock);
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn invalid_focus_tool_is_a_usage_error() {
    let root = temp_root("focus-usage");
    let ctx = Context::new(
        env_for(&root),
        Platform::Linux,
        Arc::new(server::CommandLauncher),
        Arc::new(RecordingOpener::new(OpenOutcome::Failed)),
    );
    let mut out = Vec::new();
    let mut err = Vec::new();
    let args = vec!["--focus".to_string(), "catalog".to_string()];
    let code = run(&args, &ctx, &mut out, &mut err);
    assert_eq!(code, 2);
    let text = String::from_utf8(err).unwrap();
    assert!(
        text.contains("--focus must be one of: equation, calculator, chemistry, solve, graph, handwriting, library, periodic, history"),
        "{text}"
    );
    let _ = fs::remove_dir_all(&root);
}
