//! Native window launching for the desktop shell.
//!
//! Formularly's editor is shown in Formularly's own application window, hosted
//! by the system web view in the `formularly-window` program. This module asks
//! the running window host to focus, reuse or add a window; when no host is
//! running it starts one and waits until the window is ready. A missing web
//! view or window program is reported as an error and never replaced by a
//! browser window. The default browser is only opened when the caller asks
//! for the web version explicitly.
//!
//! A focus window is another native window of the same window host for one
//! tool (`?focus=<tool>`), created with that tool's size and title. Every
//! window of the host shares the same web view profile, so the editor's
//! shared web storage and message channels reach every window.

use crate::focus::focus_window_request;
use crate::settings::{Env, Platform};
use formularly_window_ipc::ControlRequest;
use std::io;
use std::process::{Command, Stdio};
use std::sync::Mutex;

/// Result of trying to show a URL.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum OpenOutcome {
    App { program: String },
    Browser { program: String },
    /// The native window could not be shown; the message says why.
    Error { message: String },
    Failed,
}

impl OpenOutcome {
    pub fn code(&self) -> &'static str {
        match self {
            OpenOutcome::App { .. } => "app",
            OpenOutcome::Browser { .. } => "browser",
            OpenOutcome::Error { .. } => "failed",
            OpenOutcome::Failed => "failed",
        }
    }

    pub fn message(&self, url: &str) -> String {
        match self {
            OpenOutcome::App { .. } => "Opened in an app window.".to_string(),
            OpenOutcome::Browser { .. } => "Opened in your default browser.".to_string(),
            OpenOutcome::Error { message } => message.clone(),
            OpenOutcome::Failed => format!("Could not open the Formularly window. Open this address: {url}"),
        }
    }
}

/// Shows a URL in a window. Injected so the launch flow can be exercised
/// without starting a window or a browser.
pub trait WindowOpener: Send + Sync {
    fn open(&self, url: &str, prefer_browser: bool) -> OpenOutcome;

    /// Open a target in the existing window (`new_window` false) or in an
    /// additional native window (`new_window` true). The default forwards to
    /// [`WindowOpener::open`] so recording implementations keep one call per
    /// target.
    fn open_target(&self, url: &str, prefer_browser: bool, new_window: bool) -> OpenOutcome {
        let _ = new_window;
        self.open(url, prefer_browser)
    }

    /// Open a focus window for `tool` in a new native window sized for that
    /// tool. The default asks for an additional native window.
    fn open_focus(&self, url: &str, tool: &str, prefer_browser: bool) -> OpenOutcome {
        let _ = tool;
        self.open_target(url, prefer_browser, true)
    }
}

/// Opener that records calls instead of launching anything.
#[derive(Debug)]
pub struct RecordingOpener {
    pub outcome: OpenOutcome,
    calls: Mutex<Vec<(String, bool)>>,
    focus_calls: Mutex<Vec<(String, String, bool)>>,
}

impl RecordingOpener {
    pub fn new(outcome: OpenOutcome) -> Self {
        RecordingOpener {
            outcome,
            calls: Mutex::new(Vec::new()),
            focus_calls: Mutex::new(Vec::new()),
        }
    }

    pub fn calls(&self) -> Vec<(String, bool)> {
        self.calls.lock().map(|calls| calls.clone()).unwrap_or_default()
    }

    /// Recorded focus calls as `(url, tool, prefer_browser)`.
    pub fn focus_calls(&self) -> Vec<(String, String, bool)> {
        self.focus_calls
            .lock()
            .map(|calls| calls.clone())
            .unwrap_or_default()
    }
}

impl WindowOpener for RecordingOpener {
    fn open(&self, url: &str, prefer_browser: bool) -> OpenOutcome {
        if let Ok(mut calls) = self.calls.lock() {
            calls.push((url.to_string(), prefer_browser));
        }
        self.outcome.clone()
    }

    fn open_focus(&self, url: &str, tool: &str, prefer_browser: bool) -> OpenOutcome {
        if let Ok(mut calls) = self.focus_calls.lock() {
            calls.push((url.to_string(), tool.to_string(), prefer_browser));
        }
        self.outcome.clone()
    }
}

/// Command line for the web version in the system's default browser. The
/// `FORMULARLY_BROWSER` setting overrides the browser program for this
/// explicit browser mode only.
pub fn browser_command(platform: Platform, url: &str, env: &Env) -> Vec<String> {
    if let Some(override_value) = env.get("FORMULARLY_BROWSER").filter(|value| !value.is_empty()) {
        return vec![override_value.clone(), url.to_string()];
    }
    match platform {
        Platform::Windows => vec!["cmd".into(), "/C".into(), "start".into(), "".into(), url.into()],
        Platform::MacOs => vec!["open".into(), url.into()],
        Platform::Linux => vec!["xdg-open".into(), url.into()],
    }
}

fn spawn_detached(program: &str, args: &[String], env: &Env) -> io::Result<()> {
    let mut command = Command::new(program);
    // Inherit the real process environment (including Windows drive-current-
    // directory entries that `std::env::vars` cannot carry) and add the
    // caller's overrides.
    command
        .args(args)
        .envs(env)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
        command.creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP);
    }
    let mut child = command.spawn()?;
    std::thread::spawn(move || {
        let _ = child.wait();
    });
    Ok(())
}

/// Opens URLs with the real desktop: Formularly's native window, or the
/// default browser only when the caller explicitly prefers it.
pub struct SystemOpener {
    pub platform: Platform,
    pub env: Env,
}

impl SystemOpener {
    pub fn new(platform: Platform, env: Env) -> Self {
        SystemOpener { platform, env }
    }

    fn open_request(&self, request: ControlRequest) -> OpenOutcome {
        let runtime_dir = crate::settings::runtime_dir(&self.env, self.platform);
        let current_exe = std::env::current_exe().ok();
        let override_program = self.env.get("FORMULARLY_WINDOW_BINARY").cloned();
        match formularly_window_ipc::open_window(
            &runtime_dir,
            current_exe.as_deref(),
            override_program.as_deref(),
            request,
            formularly_window_ipc::READY_TIMEOUT,
        ) {
            Ok(launched) => OpenOutcome::App {
                program: launched
                    .program
                    .map(|path| path.to_string_lossy().to_string())
                    .unwrap_or_else(|| formularly_window_ipc::WINDOW_PROGRAM.to_string()),
            },
            Err(message) => OpenOutcome::Error { message },
        }
    }

    fn open_native(&self, url: &str, new_window: bool) -> OpenOutcome {
        self.open_request(ControlRequest::open(url, !new_window))
    }

    fn open_native_focus(&self, url: &str, tool: &str) -> OpenOutcome {
        self.open_request(focus_window_request(url, tool))
    }
}

impl WindowOpener for SystemOpener {
    fn open(&self, url: &str, prefer_browser: bool) -> OpenOutcome {
        if prefer_browser {
            let command = browser_command(self.platform, url, &self.env);
            if spawn_detached(&command[0], &command[1..], &self.env).is_ok() {
                return OpenOutcome::Browser { program: command[0].clone() };
            }
            return OpenOutcome::Failed;
        }
        self.open_native(url, false)
    }

    fn open_target(&self, url: &str, prefer_browser: bool, new_window: bool) -> OpenOutcome {
        if prefer_browser {
            return self.open(url, true);
        }
        self.open_native(url, new_window)
    }

    fn open_focus(&self, url: &str, tool: &str, prefer_browser: bool) -> OpenOutcome {
        if prefer_browser {
            return self.open(url, true);
        }
        self.open_native_focus(url, tool)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::path::PathBuf;
    use std::time::{Duration, Instant};

    fn env(pairs: &[(&str, &str)]) -> Env {
        pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect()
    }

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("formularly-window-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn builds_browser_commands_only_for_explicit_browser_mode() {
        let url = "http://127.0.0.1:8760/";
        assert_eq!(browser_command(Platform::Linux, url, &Env::new()), vec!["xdg-open", url]);
        assert_eq!(browser_command(Platform::MacOs, url, &Env::new()), vec!["open", url]);
        assert_eq!(browser_command(Platform::Windows, url, &Env::new()), vec!["cmd", "/C", "start", "", url]);
        let override_env = env(&[("FORMULARLY_BROWSER", "/opt/mybrowser")]);
        assert_eq!(browser_command(Platform::Linux, url, &override_env), vec!["/opt/mybrowser", url]);
    }

    #[test]
    fn messages_describe_the_outcome() {
        let url = "http://127.0.0.1:8760/";
        assert!(OpenOutcome::App { program: "formularly-window".into() }.message(url).contains("app window"));
        assert!(OpenOutcome::Browser { program: "xdg-open".into() }.message(url).contains("default browser"));
        assert!(OpenOutcome::Error { message: "WebKitGTK is missing".into() }.message(url).contains("WebKitGTK"));
        assert!(OpenOutcome::Failed.message(url).contains(url));
        assert_eq!(OpenOutcome::Failed.code(), "failed");
        assert_eq!(OpenOutcome::Error { message: String::new() }.code(), "failed");
        assert_eq!(OpenOutcome::App { program: "formularly-window".into() }.code(), "app");
    }

    #[test]
    fn recording_opener_tracks_calls_including_targets() {
        let opener = RecordingOpener::new(OpenOutcome::Browser { program: "xdg-open".into() });
        let outcome = opener.open("http://127.0.0.1:8000/", false);
        assert_eq!(outcome.code(), "browser");
        let outcome = opener.open_target("http://127.0.0.1:8000/#open=x", false, true);
        assert_eq!(outcome.code(), "browser");
        assert_eq!(
            opener.calls(),
            vec![
                ("http://127.0.0.1:8000/".to_string(), false),
                ("http://127.0.0.1:8000/#open=x".to_string(), false)
            ]
        );
    }

    #[cfg(unix)]
    #[test]
    fn browser_override_is_only_used_in_explicit_browser_mode() {
        use std::os::unix::fs::PermissionsExt;
        let dir = temp_dir("browser-only");
        let script = dir.join("fake-browser");
        let log = dir.join("args.txt");
        fs::write(&script, format!("#!/bin/sh\nprintf '%s\\n' \"$@\" >> '{}'\n", log.display())).unwrap();
        fs::set_permissions(&script, fs::Permissions::from_mode(0o755)).unwrap();

        // Explicit browser mode starts the configured browser with the URL.
        let opener = SystemOpener::new(
            Platform::Linux,
            env(&[
                ("FORMULARLY_BROWSER", script.to_str().unwrap()),
                ("PATH", ""),
                ("FORMULARLY_RUNTIME_DIR", dir.join("run").to_str().unwrap()),
            ]),
        );
        let outcome = opener.open("http://127.0.0.1:8760/", true);
        assert!(matches!(outcome, OpenOutcome::Browser { .. }), "{outcome:?}");
        let deadline = Instant::now() + Duration::from_secs(5);
        let mut content = String::new();
        while Instant::now() < deadline {
            content = fs::read_to_string(&log).unwrap_or_default();
            if !content.is_empty() {
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        assert!(content.contains("http://127.0.0.1:8760/"), "{content}");
        assert!(!content.contains("--app="), "{content}");
        assert!(!content.contains("--window-size"), "{content}");

        // Default mode never starts the configured browser, even when the
        // native window program is missing: it reports the error instead.
        let before = fs::read_to_string(&log).unwrap_or_default();
        let missing = SystemOpener::new(
            Platform::Linux,
            env(&[
                ("FORMULARLY_BROWSER", script.to_str().unwrap()),
                ("FORMULARLY_WINDOW_BINARY", "/nonexistent/formularly-window"),
                ("PATH", ""),
                ("FORMULARLY_RUNTIME_DIR", dir.join("run").to_str().unwrap()),
            ]),
        );
        let outcome = missing.open("http://127.0.0.1:8760/", false);
        match &outcome {
            OpenOutcome::Error { message } => assert!(message.contains("FORMULARLY_WINDOW_BINARY"), "{message}"),
            other => panic!("expected a native window error, got {other:?}"),
        }
        std::thread::sleep(Duration::from_millis(120));
        assert_eq!(fs::read_to_string(&log).unwrap_or_default(), before, "no browser may start");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_native_window_program_is_reported_clearly() {
        let dir = temp_dir("missing");
        let opener = SystemOpener::new(
            Platform::Linux,
            env(&[
                ("FORMULARLY_RUNTIME_DIR", dir.join("run").to_str().unwrap()),
                ("FORMULARLY_WINDOW_BINARY", ""),
            ]),
        );
        let outcome = opener.open("http://127.0.0.1:8760/", false);
        match outcome {
            OpenOutcome::Error { message } => {
                assert!(message.contains("window program is missing"), "{message}");
                assert!(!message.contains("default browser"), "{message}");
            }
            other => panic!("expected an error, got {other:?}"),
        }
        let _ = fs::remove_dir_all(&dir);
    }

    struct MockWindowHost {
        requests: std::sync::Arc<std::sync::Mutex<Vec<serde_json::Value>>>,
        stop: std::sync::Arc<std::sync::atomic::AtomicBool>,
        join: Option<std::thread::JoinHandle<()>>,
        secret: String,
        port: u16,
    }

    impl MockWindowHost {
        fn start(run_dir: &std::path::Path) -> MockWindowHost {
            use std::io::{BufRead, BufReader, Write};
            use std::net::TcpListener;
            use std::sync::atomic::{AtomicBool, Ordering};
            use std::sync::{Arc, Mutex};
            let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
            let port = listener.local_addr().unwrap().port();
            listener.set_nonblocking(true).unwrap();
            let secret = formularly_window_ipc::new_secret().unwrap();
            let record = formularly_window_ipc::WindowHostRecord::new(
                port,
                secret.clone(),
                "http://127.0.0.1:8760/".into(),
            );
            formularly_window_ipc::write_record(&formularly_window_ipc::record_path(run_dir), &record).unwrap();
            let requests: Arc<Mutex<Vec<serde_json::Value>>> = Arc::new(Mutex::new(Vec::new()));
            let seen = requests.clone();
            let stop = Arc::new(AtomicBool::new(false));
            let stop_thread = stop.clone();
            let join = std::thread::spawn(move || {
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
                                if let Ok(value) = serde_json::from_str::<serde_json::Value>(line.trim()) {
                                    seen.lock().unwrap().push(value);
                                }
                                let mut writer = stream;
                                let _ = writer.write_all(b"{\"ok\":true,\"opened\":\"opened\",\"windowId\":1}\n");
                                let _ = writer.flush();
                            }
                        }
                        Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                            std::thread::sleep(Duration::from_millis(5));
                        }
                        Err(_) => break,
                    }
                }
            });
            MockWindowHost { requests, stop, join: Some(join), secret, port }
        }

        fn requests(&self) -> Vec<serde_json::Value> {
            self.requests.lock().unwrap().clone()
        }
    }

    impl Drop for MockWindowHost {
        fn drop(&mut self) {
            self.stop.store(true, std::sync::atomic::Ordering::SeqCst);
            if let Some(join) = self.join.take() {
                let _ = join.join();
            }
        }
    }

    #[test]
    fn recording_opener_tracks_focus_calls_separately() {
        let opener = RecordingOpener::new(OpenOutcome::App { program: "formularly-window".into() });
        let outcome = opener.open_focus("http://127.0.0.1:8000/?focus=solve&win=w1", "solve", false);
        assert_eq!(outcome.code(), "app");
        assert_eq!(
            opener.focus_calls(),
            vec![(
                "http://127.0.0.1:8000/?focus=solve&win=w1".to_string(),
                "solve".to_string(),
                false
            )]
        );
        assert!(opener.calls().is_empty(), "focus opens are recorded separately");
        let outcome = opener.open_target("http://127.0.0.1:8000/#open=x", false, true);
        assert_eq!(outcome.code(), "app");
        assert_eq!(opener.focus_calls().len(), 1);
    }

    #[test]
    fn focus_windows_are_opened_through_the_native_window_host() {
        let dir = temp_dir("focus-host");
        let run_dir = dir.join("run");
        fs::create_dir_all(&run_dir).unwrap();
        let host = MockWindowHost::start(&run_dir);
        let record = formularly_window_ipc::read_record(&formularly_window_ipc::record_path(&run_dir))
            .unwrap()
            .unwrap();
        assert_eq!(record.port, host.port, "record path {:?}", formularly_window_ipc::record_path(&run_dir));
        let opener = SystemOpener::new(
            Platform::Linux,
            env(&[("FORMULARLY_RUNTIME_DIR", run_dir.to_str().unwrap())]),
        );
        for tool in formularly_core::focus::FOCUS_TOOLS {
            let url = format!("http://127.0.0.1:8760/?focus={tool}");
            let outcome = opener.open_focus(&url, tool, false);
            assert!(matches!(outcome, OpenOutcome::App { .. }), "{tool}: {outcome:?}");
        }
        let requests = host.requests();
        assert_eq!(requests.len(), formularly_core::focus::FOCUS_TOOLS.len());
        for (index, tool) in formularly_core::focus::FOCUS_TOOLS.iter().enumerate() {
            let (width, height) = formularly_core::focus::focus_window_size(tool).unwrap();
            let request = &requests[index];
            assert_eq!(request["secret"], serde_json::json!(host.secret));
            assert_eq!(request["action"], serde_json::json!("open-new"), "{request}");
            assert_eq!(
                request["url"],
                serde_json::json!(format!("http://127.0.0.1:8760/?focus={tool}"))
            );
            assert_eq!(request["width"], serde_json::json!(width), "{tool}");
            assert_eq!(request["height"], serde_json::json!(height), "{tool}");
            assert_eq!(request["minWidth"], serde_json::json!(formularly_core::focus::FOCUS_MIN_WIDTH));
            assert_eq!(request["minHeight"], serde_json::json!(formularly_core::focus::FOCUS_MIN_HEIGHT));
            let title = request["title"].as_str().unwrap();
            assert!(title.contains(formularly_core::focus::focus_tool_label(tool).unwrap()), "{title}");
            assert!(title.contains("Formularly"), "{title}");
        }
        let _ = fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn focus_window_never_starts_a_browser_in_default_mode() {
        use std::os::unix::fs::PermissionsExt;
        let dir = temp_dir("focus-no-browser");
        let run_dir = dir.join("run");
        fs::create_dir_all(&run_dir).unwrap();
        let script = dir.join("fake-browser");
        let log = dir.join("browser.log");
        fs::write(&script, format!("#!/bin/sh\nprintf '%s\\n' \"$@\" >> '{}'\n", log.display())).unwrap();
        fs::set_permissions(&script, fs::Permissions::from_mode(0o755)).unwrap();

        // A missing window host program is reported as an error; the browser
        // is not started for a focus window.
        let opener = SystemOpener::new(
            Platform::Linux,
            env(&[
                ("FORMULARLY_RUNTIME_DIR", run_dir.to_str().unwrap()),
                ("FORMULARLY_WINDOW_BINARY", "/nonexistent/formularly-window"),
                ("FORMULARLY_BROWSER", script.to_str().unwrap()),
                ("PATH", ""),
            ]),
        );
        let outcome = opener.open_focus("http://127.0.0.1:8760/?focus=graph", "graph", false);
        match &outcome {
            OpenOutcome::Error { message } => assert!(message.contains("FORMULARLY_WINDOW_BINARY"), "{message}"),
            other => panic!("expected a native window error, got {other:?}"),
        }
        std::thread::sleep(Duration::from_millis(120));
        assert!(!log.exists(), "no browser may start for a focus window");

        // Explicit browser mode is the only path to the browser for a focus window.
        let outcome = opener.open_focus("http://127.0.0.1:8760/?focus=graph", "graph", true);
        assert!(matches!(outcome, OpenOutcome::Browser { .. }), "{outcome:?}");
        let deadline = Instant::now() + Duration::from_secs(5);
        let mut content = String::new();
        while Instant::now() < deadline {
            content = fs::read_to_string(&log).unwrap_or_default();
            if !content.is_empty() {
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        assert!(content.contains("http://127.0.0.1:8760/?focus=graph"), "{content}");
        assert!(!content.contains("--app="), "{content}");
        assert!(!content.contains("--window-size"), "{content}");
        let _ = fs::remove_dir_all(&dir);
    }
}
