//! Local service discovery, port checks, health probing and process
//! supervision.
//!
//! The desktop shell starts the local Formularly service (`formularly serve`)
//! on a loopback port, waits until `/api/health` answers, and stops it again
//! when the window closes. An existing service is reused: the health payload
//! must report `ok: true` and `name: "Formularly"`, so a random local server
//! on the same port is never mistaken for Formularly.

use crate::http::{self, BaseUrl};
use crate::settings::Env;
use serde_json::Value;
use std::fmt;
use std::io;
use std::net::{TcpListener, TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

pub const DEFAULT_PROBE_TIMEOUT: Duration = Duration::from_millis(1500);
pub const DEFAULT_STARTUP_TIMEOUT: Duration = Duration::from_secs(30);
pub const PORT_CONNECT_TIMEOUT: Duration = Duration::from_millis(300);
pub const HEALTH_POLL_INTERVAL: Duration = Duration::from_millis(100);

/// Health information returned by `/api/health`.
#[derive(Debug, Clone, PartialEq)]
pub struct Health {
    pub ok: bool,
    pub name: Option<String>,
    pub version: Option<String>,
    pub raw: Value,
}

impl Health {
    pub fn from_value(value: &Value) -> Option<Health> {
        let object = value.as_object()?;
        if object.get("ok").and_then(|v| v.as_bool()) != Some(true) {
            return None;
        }
        if object.get("name").and_then(|v| v.as_str()) != Some(crate::settings::APP_NAME) {
            return None;
        }
        Some(Health {
            ok: true,
            name: object.get("name").and_then(|v| v.as_str()).map(|s| s.to_string()),
            version: object.get("version").and_then(|v| v.as_str()).map(|s| s.to_string()),
            raw: value.clone(),
        })
    }
}

pub fn default_port(https: bool) -> u16 {
    if https {
        crate::settings::DEFAULT_HTTPS_PORT
    } else {
        crate::settings::DEFAULT_HTTP_PORT
    }
}

/// Host name as it should appear in a browser address.
pub fn browser_host(host: &str, https: bool) -> String {
    if host.is_empty() || host == "0.0.0.0" {
        return if https { "localhost".to_string() } else { "127.0.0.1".to_string() };
    }
    if host == "::" {
        return "[::1]".to_string();
    }
    if host.contains(':') && !host.starts_with('[') {
        return format!("[{host}]");
    }
    if https && (host == "127.0.0.1" || host == "localhost") {
        return "localhost".to_string();
    }
    host.to_string()
}

/// Base address with a trailing slash, as used by the browser window.
pub fn build_url(scheme: &str, host: &str, port: u16) -> String {
    format!("{scheme}://{}:{port}/", browser_host(host, scheme == "https"))
}

/// True when nothing listens on `host:port` and the port can be bound.
/// The connect probe is capped at [`PORT_CONNECT_TIMEOUT`], so a closed port
/// on a system with slow connection refusals never stalls startup.
pub fn port_is_free(host: &str, port: u16, connect_timeout: Duration) -> bool {
    if port == 0 {
        return true;
    }
    if let Ok(addrs) = (host, port).to_socket_addrs() {
        for addr in addrs {
            if TcpStream::connect_timeout(&addr, connect_timeout).is_ok() {
                return false;
            }
        }
    }
    TcpListener::bind((host, port)).is_ok()
}

/// Ask the operating system for a free loopback port.
pub fn find_free_port(host: &str) -> io::Result<u16> {
    let listener = TcpListener::bind((host, 0))?;
    Ok(listener.local_addr()?.port())
}

/// Probe `/api/health`. Returns the payload only when the service reports
/// `ok: true` and `name: "Formularly"`.
pub fn probe_health(url: &str, timeout: Duration) -> Option<Health> {
    let base = BaseUrl::parse(url).ok()?;
    let (status, value) = http::get_json(&base, "/api/health", timeout).ok()?;
    if status != 200 {
        return None;
    }
    Health::from_value(&value)
}

/// Wait until `/api/health` answers or the timeout passes.
pub fn wait_for_health(url: &str, timeout: Duration, poll: Duration) -> Option<Health> {
    let deadline = Instant::now() + timeout;
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return None;
        }
        let probe_timeout = remaining.min(Duration::from_secs(1)).max(Duration::from_millis(100));
        if let Some(health) = probe_health(url, probe_timeout) {
            return Some(health);
        }
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return None;
        }
        std::thread::sleep(poll.min(remaining));
    }
}

/// Command line used to run the local service.
pub fn build_server_args(
    host: &str,
    port: u16,
    https: bool,
    mcp_port: Option<u16>,
    verbose: bool,
) -> Vec<String> {
    let mut args = vec![
        "serve".to_string(),
        "--host".to_string(),
        host.to_string(),
        "--port".to_string(),
        port.to_string(),
    ];
    if https {
        args.push("--https".to_string());
    }
    if let Some(mcp_port) = mcp_port {
        args.push("--mcp-port".to_string());
        args.push(mcp_port.to_string());
    }
    if verbose {
        args.push("-v".to_string());
    }
    args
}

/// Description of one service launch.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ServerSpec {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub url: String,
    pub host: String,
    pub port: u16,
    /// Path of the desktop shell's instance record, handed to the service as
    /// `FORMULARLY_DESKTOP_CHANNEL` so the editor can ask the shell to open
    /// focus windows. `None` for a standalone service.
    pub desktop_channel: Option<PathBuf>,
}

impl ServerSpec {
    pub fn command_line(&self) -> String {
        let mut parts = vec![quote_argument(&self.program.to_string_lossy())];
        parts.extend(self.args.iter().map(|arg| quote_argument(arg)));
        parts.join(" ")
    }
}

fn quote_argument(arg: &str) -> String {
    if !arg.is_empty() && arg.chars().all(|c| c.is_ascii_alphanumeric() || "-_./:=@+\\".contains(c)) {
        arg.to_string()
    } else {
        format!("'{}'", arg.replace('\'', "'\\''"))
    }
}

/// Find the `formularly` executable that serves the application.
pub fn resolve_server_program(env: &Env, current_exe: Option<&Path>, explicit: Option<&Path>) -> PathBuf {
    if let Some(path) = explicit {
        if !path.as_os_str().is_empty() {
            return path.to_path_buf();
        }
    }
    if let Some(value) = env.get("FORMULARLY_SERVER_BIN").filter(|v| !v.is_empty()) {
        return PathBuf::from(value);
    }
    let name = if cfg!(windows) { "formularly.exe" } else { "formularly" };
    if let Some(exe) = current_exe {
        if let Some(dir) = exe.parent() {
            let sibling = dir.join(name);
            if sibling.is_file() {
                return sibling;
            }
        }
    }
    PathBuf::from(name)
}

/// A running service process.
pub trait ServerHandle: Send {
    fn stop(&mut self) -> Result<(), String>;
    fn is_running(&mut self) -> bool;
}

/// Starts the service process.
pub trait ServerLauncher: Send + Sync {
    fn launch(&self, spec: &ServerSpec) -> Result<Box<dyn ServerHandle>, String>;
}

/// Launches `formularly serve` as a child process.
#[derive(Debug, Default, Clone, Copy)]
pub struct CommandLauncher;

pub struct ServerProcess {
    child: Option<Child>,
}

impl ServerHandle for ServerProcess {
    fn stop(&mut self) -> Result<(), String> {
        if let Some(mut child) = self.child.take() {
            match child.kill() {
                Ok(()) => {
                    let _ = child.wait();
                    Ok(())
                }
                Err(e) if e.kind() == io::ErrorKind::InvalidInput => {
                    let _ = child.wait();
                    Ok(())
                }
                Err(e) => Err(format!("Could not stop the server: {e}")),
            }
        } else {
            Ok(())
        }
    }

    fn is_running(&mut self) -> bool {
        match self.child.as_mut() {
            Some(child) => matches!(child.try_wait(), Ok(None)),
            None => false,
        }
    }
}

impl Drop for ServerProcess {
    fn drop(&mut self) {
        let _ = self.stop();
    }
}

impl ServerLauncher for CommandLauncher {
    fn launch(&self, spec: &ServerSpec) -> Result<Box<dyn ServerHandle>, String> {
        let mut command = Command::new(&spec.program);
        command
            .args(&spec.args)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        if let Some(channel) = &spec.desktop_channel {
            command.env("FORMULARLY_DESKTOP_CHANNEL", channel);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            command.creation_flags(CREATE_NO_WINDOW);
        }
        let child = command
            .spawn()
            .map_err(|e| format!("Could not start the server {}: {e}", spec.program.display()))?;
        Ok(Box::new(ServerProcess { child: Some(child) }))
    }
}

/// Everything needed to start (or reuse) the local service.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LaunchRequest {
    pub program: PathBuf,
    pub host: String,
    pub preferred_port: u16,
    pub explicit_port: bool,
    pub https: bool,
    pub mcp_port: Option<u16>,
    pub verbose: bool,
    /// Reuse a Formularly service already listening on the preferred port.
    pub allow_reuse: bool,
    /// Path of the desktop shell's instance record for focus-window requests.
    pub desktop_channel: Option<PathBuf>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LaunchError {
    PortInUse(u16),
    Spawn(String),
    NotReady,
}

impl fmt::Display for LaunchError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            LaunchError::PortInUse(port) => {
                write!(f, "Port {port} is already in use. Choose a different port with --port.")
            }
            LaunchError::Spawn(message) => f.write_str(message),
            LaunchError::NotReady => f.write_str("the local server did not become ready in time."),
        }
    }
}

impl std::error::Error for LaunchError {}

/// Either a freshly started service or an existing Formularly service that
/// answered on the requested address.
pub enum StartOutcome {
    Started {
        handle: Box<dyn ServerHandle>,
        url: String,
        port: u16,
        note: Option<String>,
        health: Health,
    },
    AlreadyRunning {
        url: String,
        health: Health,
    },
}

impl fmt::Debug for StartOutcome {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            StartOutcome::Started { url, port, note, .. } => f
                .debug_struct("Started")
                .field("url", url)
                .field("port", port)
                .field("note", note)
                .finish(),
            StartOutcome::AlreadyRunning { url, .. } => {
                f.debug_struct("AlreadyRunning").field("url", url).finish()
            }
        }
    }
}

/// Start the service, or reuse a Formularly service already listening on the
/// preferred port.
///
/// An explicitly requested port that is taken by another program is an error;
/// the default port falls back to an operating-system assigned free port. A
/// Formularly service already running on the port is returned as
/// [`StartOutcome::AlreadyRunning`].
pub fn start_or_reuse(
    launcher: &dyn ServerLauncher,
    request: &LaunchRequest,
    probe_timeout: Duration,
    startup_timeout: Duration,
) -> Result<StartOutcome, LaunchError> {
    let scheme = if request.https { "https" } else { "http" };
    let mut port = request.preferred_port;
    let mut note: Option<String> = None;
    if port == 0 {
        port = find_free_port(&request.host).map_err(|e| LaunchError::Spawn(format!("Could not find a free port: {e}")))?;
    } else if !port_is_free(&request.host, port, PORT_CONNECT_TIMEOUT.min(probe_timeout)) {
        let url = build_url(scheme, &request.host, port);
        if request.allow_reuse {
            if let Some(health) = probe_health(&url, probe_timeout) {
                return Ok(StartOutcome::AlreadyRunning { url, health });
            }
        }
        if request.explicit_port {
            return Err(LaunchError::PortInUse(port));
        }
        let actual = find_free_port(&request.host)
            .map_err(|e| LaunchError::Spawn(format!("Could not find a free port: {e}")))?;
        note = Some(format!("Port {port} is in use; using port {actual} instead."));
        port = actual;
    }
    let url = build_url(scheme, &request.host, port);
    let args = build_server_args(&request.host, port, request.https, request.mcp_port, request.verbose);
    let spec = ServerSpec {
        program: request.program.clone(),
        args,
        url: url.clone(),
        host: request.host.clone(),
        port,
        desktop_channel: request.desktop_channel.clone(),
    };
    let mut handle = launcher.launch(&spec).map_err(LaunchError::Spawn)?;
    match wait_for_health(&url, startup_timeout, HEALTH_POLL_INTERVAL) {
        Some(health) => {
            if !handle.is_running() {
                let _ = handle.stop();
                if request.allow_reuse {
                    if let Some(existing) = probe_health(&url, probe_timeout) {
                        return Ok(StartOutcome::AlreadyRunning { url, health: existing });
                    }
                }
                return Err(LaunchError::NotReady);
            }
            Ok(StartOutcome::Started { handle, url, port, note, health })
        }
        None => {
            let _ = handle.stop();
            Err(LaunchError::NotReady)
        }
    }
}

/// Read a duration in seconds from the environment, for diagnostics and
/// slow machines. Invalid values fall back to the default.
pub fn env_duration(env: &Env, key: &str, default: Duration) -> Duration {
    match env.get(key).and_then(|v| v.trim().parse::<f64>().ok()) {
        Some(seconds) if seconds.is_finite() && seconds > 0.0 => Duration::from_secs_f64(seconds),
        _ => default,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::settings::Env;
    use std::collections::BTreeMap;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::{Arc, Mutex};
    use std::thread;

    fn body_response(body: &str) -> Vec<u8> {
        format!(
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
            body.len(),
            body
        )
        .into_bytes()
    }

    struct MockServer {
        port: u16,
        stop: Arc<AtomicBool>,
        join: Option<thread::JoinHandle<()>>,
    }

    impl MockServer {
        fn start(port: u16, body: &'static str) -> MockServer {
            let listener = TcpListener::bind(("127.0.0.1", port)).unwrap();
            let port = listener.local_addr().unwrap().port();
            listener.set_nonblocking(true).unwrap();
            let stop = Arc::new(AtomicBool::new(false));
            let stop_thread = stop.clone();
            let join = thread::spawn(move || {
                while !stop_thread.load(Ordering::SeqCst) {
                    match listener.accept() {
                        Ok((mut stream, _)) => {
                            // On macOS an accepted connection inherits the
                            // listener's non-blocking mode; read it blocking.
                            let _ = stream.set_nonblocking(false);
                            let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
                            let mut buffer = [0u8; 2048];
                            let _ = stream.read(&mut buffer);
                            let _ = stream.write_all(&body_response(body));
                            let _ = stream.flush();
                        }
                        Err(e) if e.kind() == io::ErrorKind::WouldBlock => thread::sleep(Duration::from_millis(10)),
                        Err(_) => break,
                    }
                }
            });
            MockServer { port, stop, join: Some(join) }
        }
    }

    impl Drop for MockServer {
        fn drop(&mut self) {
            self.stop.store(true, Ordering::SeqCst);
            if let Some(join) = self.join.take() {
                let _ = join.join();
            }
        }
    }

    #[derive(Clone)]
    struct MockLauncher {
        specs: Arc<Mutex<Vec<ServerSpec>>>,
        fail: Option<String>,
        stop_flag: Arc<AtomicBool>,
    }

    struct MockHandle {
        stop: Arc<AtomicBool>,
        running: Arc<AtomicBool>,
    }

    impl ServerHandle for MockHandle {
        fn stop(&mut self) -> Result<(), String> {
            self.stop.store(true, Ordering::SeqCst);
            self.running.store(false, Ordering::SeqCst);
            Ok(())
        }
        fn is_running(&mut self) -> bool {
            self.running.load(Ordering::SeqCst)
        }
    }

    impl ServerLauncher for MockLauncher {
        fn launch(&self, spec: &ServerSpec) -> Result<Box<dyn ServerHandle>, String> {
            self.specs.lock().unwrap().push(spec.clone());
            if let Some(error) = &self.fail {
                return Err(error.clone());
            }
            let stop = self.stop_flag.clone();
            let running = Arc::new(AtomicBool::new(true));
            let running_thread = running.clone();
            let port = spec.port;
            let listener = TcpListener::bind(("127.0.0.1", port)).map_err(|e| format!("bind: {e}"))?;
            listener.set_nonblocking(true).unwrap();
            thread::spawn(move || {
                while running_thread.load(Ordering::SeqCst) && !stop.load(Ordering::SeqCst) {
                    match listener.accept() {
                        Ok((mut stream, _)) => {
                            // On macOS an accepted connection inherits the
                            // listener's non-blocking mode; read it blocking.
                            let _ = stream.set_nonblocking(false);
                            let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
                            let mut buffer = [0u8; 2048];
                            let _ = stream.read(&mut buffer);
                            let body = r#"{"ok":true,"name":"Formularly","version":"0.4.1.0"}"#;
                            let _ = stream.write_all(&body_response(body));
                            let _ = stream.flush();
                        }
                        Err(e) if e.kind() == io::ErrorKind::WouldBlock => thread::sleep(Duration::from_millis(5)),
                        Err(_) => break,
                    }
                }
            });
            Ok(Box::new(MockHandle { stop: self.stop_flag.clone(), running }))
        }
    }

    fn launcher() -> (MockLauncher, Arc<Mutex<Vec<ServerSpec>>>) {
        let specs = Arc::new(Mutex::new(Vec::new()));
        (
            MockLauncher { specs: specs.clone(), fail: None, stop_flag: Arc::new(AtomicBool::new(false)) },
            specs,
        )
    }

    #[test]
    fn browser_hosts_and_urls() {
        assert_eq!(browser_host("127.0.0.1", false), "127.0.0.1");
        assert_eq!(browser_host("127.0.0.1", true), "localhost");
        assert_eq!(browser_host("localhost", false), "localhost");
        assert_eq!(browser_host("0.0.0.0", false), "127.0.0.1");
        assert_eq!(browser_host("0.0.0.0", true), "localhost");
        assert_eq!(browser_host("::", false), "[::1]");
        assert_eq!(browser_host("fe80::1", false), "[fe80::1]");
        assert_eq!(browser_host("[::1]", false), "[::1]");
        assert_eq!(build_url("http", "127.0.0.1", 8000), "http://127.0.0.1:8000/");
        assert_eq!(build_url("https", "127.0.0.1", 8443), "https://localhost:8443/");
        assert_eq!(default_port(false), 8000);
        assert_eq!(default_port(true), 8443);
    }

    #[test]
    fn port_probe_is_fast_and_detects_listeners() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let started = Instant::now();
        assert!(!port_is_free("127.0.0.1", port, Duration::from_millis(200)));
        assert!(started.elapsed() < Duration::from_secs(2));
        drop(listener);
        assert!(port_is_free("127.0.0.1", port, Duration::from_millis(200)));
        assert!(port_is_free("127.0.0.1", 0, Duration::from_millis(200)));

        let free = find_free_port("127.0.0.1").unwrap();
        assert_ne!(free, 0);
        let probe = TcpListener::bind(("127.0.0.1", free));
        assert!(probe.is_ok());
    }

    #[test]
    fn health_probe_requires_formularly_payload() {
        let server = MockServer::start(0, r#"{"ok":true,"name":"Formularly","version":"0.4.1.0"}"#);
        let url = format!("http://127.0.0.1:{}/", server.port);
        let health = probe_health(&url, Duration::from_secs(2)).unwrap();
        assert_eq!(health.name.as_deref(), Some("Formularly"));
        assert_eq!(health.version.as_deref(), Some("0.4.1.0"));
        drop(server);

        let other = MockServer::start(0, r#"{"ok":true,"name":"SomethingElse"}"#);
        let url = format!("http://127.0.0.1:{}/", other.port);
        assert!(probe_health(&url, Duration::from_millis(500)).is_none());
        drop(other);

        let unhealthy = MockServer::start(0, r#"{"ok":false,"name":"Formularly"}"#);
        let url = format!("http://127.0.0.1:{}/", unhealthy.port);
        assert!(probe_health(&url, Duration::from_millis(500)).is_none());
    }

    #[test]
    fn wait_for_health_gives_up_quickly() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let started = Instant::now();
        let health = wait_for_health(
            &format!("http://127.0.0.1:{port}/"),
            Duration::from_millis(250),
            Duration::from_millis(20),
        );
        assert!(health.is_none());
        assert!(started.elapsed() < Duration::from_secs(2));
    }

    #[test]
    fn starts_a_service_and_waits_for_health() {
        let (launcher, specs) = launcher();
        let request = LaunchRequest {
            program: PathBuf::from("formularly"),
            host: "127.0.0.1".into(),
            preferred_port: 0,
            explicit_port: false,
            https: false,
            mcp_port: Some(8765),
            verbose: true,
            allow_reuse: true,
            desktop_channel: None,
        };
        let outcome = start_or_reuse(&launcher, &request, Duration::from_millis(500), Duration::from_secs(5)).unwrap();
        let (mut handle, url, port) = match outcome {
            StartOutcome::Started { mut handle, url, port, note, health } => {
                assert!(note.is_none());
                assert_eq!(health.version.as_deref(), Some("0.4.1.0"));
                assert!(handle.is_running());
                (handle, url, port)
            }
            other => panic!("expected Started, got {other:?}"),
        };
        let recorded = specs.lock().unwrap().clone();
        assert_eq!(recorded.len(), 1);
        assert_eq!(recorded[0].port, port);
        assert_eq!(recorded[0].args[0], "serve");
        assert!(recorded[0].args.contains(&"--mcp-port".to_string()));
        assert!(recorded[0].args.contains(&"-v".to_string()));
        assert!(url.starts_with(&format!("http://127.0.0.1:{port}/")));
        handle.stop().unwrap();
        assert!(!handle.is_running());
    }

    #[test]
    fn reuses_a_running_formularly_service() {
        let server = MockServer::start(0, r#"{"ok":true,"name":"Formularly","version":"0.4.1.0"}"#);
        let (launcher, specs) = launcher();
        let request = LaunchRequest {
            program: PathBuf::from("formularly"),
            host: "127.0.0.1".into(),
            preferred_port: server.port,
            explicit_port: false,
            https: false,
            mcp_port: None,
            verbose: false,
            allow_reuse: true,
            desktop_channel: None,
        };
        let outcome = start_or_reuse(&launcher, &request, Duration::from_millis(500), Duration::from_secs(2)).unwrap();
        match outcome {
            StartOutcome::AlreadyRunning { url, health } => {
                assert_eq!(url, format!("http://127.0.0.1:{}/", server.port));
                assert_eq!(health.name.as_deref(), Some("Formularly"));
            }
            other => panic!("expected AlreadyRunning, got {other:?}"),
        }
        assert!(specs.lock().unwrap().is_empty());
    }

    #[test]
    fn explicit_port_taken_by_another_program_is_reported() {
        let server = MockServer::start(0, r#"{"ok":true,"name":"Other"}"#);
        let (launcher, specs) = launcher();
        let request = LaunchRequest {
            program: PathBuf::from("formularly"),
            host: "127.0.0.1".into(),
            preferred_port: server.port,
            explicit_port: true,
            https: false,
            mcp_port: None,
            verbose: false,
            allow_reuse: true,
            desktop_channel: None,
        };
        let error = start_or_reuse(&launcher, &request, Duration::from_millis(400), Duration::from_secs(2)).unwrap_err();
        assert_eq!(error, LaunchError::PortInUse(server.port));
        assert_eq!(
            error.to_string(),
            format!("Port {} is already in use. Choose a different port with --port.", server.port)
        );
        assert!(specs.lock().unwrap().is_empty());
    }

    #[test]
    fn default_port_taken_by_another_program_falls_back_to_a_free_port() {
        let server = MockServer::start(0, r#"{"ok":true,"name":"Other"}"#);
        let (launcher, specs) = launcher();
        let request = LaunchRequest {
            program: PathBuf::from("formularly"),
            host: "127.0.0.1".into(),
            preferred_port: server.port,
            explicit_port: false,
            https: false,
            mcp_port: None,
            verbose: false,
            allow_reuse: true,
            desktop_channel: None,
        };
        let outcome = start_or_reuse(&launcher, &request, Duration::from_millis(400), Duration::from_secs(5)).unwrap();
        match outcome {
            StartOutcome::Started { mut handle, port, note, .. } => {
                assert_ne!(port, server.port);
                assert_eq!(note.unwrap(), format!("Port {} is in use; using port {port} instead.", server.port));
                handle.stop().unwrap();
            }
            other => panic!("expected Started, got {other:?}"),
        }
        assert_eq!(specs.lock().unwrap().len(), 1);
    }

    #[test]
    fn new_instance_ignores_a_running_service_on_the_default_port() {
        let server = MockServer::start(0, r#"{"ok":true,"name":"Formularly","version":"0.4.1.0"}"#);
        let (launcher, specs) = launcher();
        let request = LaunchRequest {
            program: PathBuf::from("formularly"),
            host: "127.0.0.1".into(),
            preferred_port: server.port,
            explicit_port: false,
            https: false,
            mcp_port: None,
            verbose: false,
            allow_reuse: false,
            desktop_channel: None,
        };
        let outcome = start_or_reuse(&launcher, &request, Duration::from_millis(400), Duration::from_secs(5)).unwrap();
        match outcome {
            StartOutcome::Started { mut handle, port, note, .. } => {
                assert_ne!(port, server.port);
                assert!(note.unwrap().contains("is in use; using port"));
                handle.stop().unwrap();
            }
            other => panic!("expected a new service, got {other:?}"),
        }
        assert_eq!(specs.lock().unwrap().len(), 1);
        assert_ne!(specs.lock().unwrap()[0].port, server.port);
    }

    #[test]
    fn launch_and_readiness_failures_are_reported() {
        let specs = Arc::new(Mutex::new(Vec::new()));
        let failing_launcher = MockLauncher {
            specs,
            fail: Some("Could not start the server formularly: No such file".into()),
            stop_flag: Arc::new(AtomicBool::new(false)),
        };
        let request = LaunchRequest {
            program: PathBuf::from("formularly"),
            host: "127.0.0.1".into(),
            preferred_port: 0,
            explicit_port: false,
            https: false,
            mcp_port: None,
            verbose: false,
            allow_reuse: true,
            desktop_channel: None,
        };
        let error = start_or_reuse(&failing_launcher, &request, Duration::from_millis(200), Duration::from_secs(1)).unwrap_err();
        assert!(matches!(error, LaunchError::Spawn(_)));
        assert!(error.to_string().contains("Could not start the server"));

        let port = find_free_port("127.0.0.1").unwrap();
        let request = LaunchRequest {
            program: PathBuf::from("formularly"),
            host: "127.0.0.1".into(),
            preferred_port: port,
            explicit_port: true,
            https: false,
            mcp_port: None,
            verbose: false,
            allow_reuse: true,
            desktop_channel: None,
        };
        struct SilentLauncher;
        struct SilentHandle;
        impl ServerHandle for SilentHandle {
            fn stop(&mut self) -> Result<(), String> {
                Ok(())
            }
            fn is_running(&mut self) -> bool {
                true
            }
        }
        impl ServerLauncher for SilentLauncher {
            fn launch(&self, _spec: &ServerSpec) -> Result<Box<dyn ServerHandle>, String> {
                Ok(Box::new(SilentHandle))
            }
        }
        let started = Instant::now();
        let error = start_or_reuse(&SilentLauncher, &request, Duration::from_millis(200), Duration::from_millis(300)).unwrap_err();
        assert_eq!(error, LaunchError::NotReady);
        assert_eq!(error.to_string(), "the local server did not become ready in time.");
        assert!(started.elapsed() < Duration::from_secs(3));
    }

    #[test]
    fn server_program_resolution_prefers_explicit_then_env_then_sibling() {
        let empty = BTreeMap::new();
        assert_eq!(
            resolve_server_program(&empty, Some(Path::new("/opt/app/formularly-desktop")), Some(Path::new("/custom/formularly"))),
            PathBuf::from("/custom/formularly")
        );
        let mut env = Env::new();
        env.insert("FORMULARLY_SERVER_BIN".into(), "/srv/formularly".into());
        assert_eq!(resolve_server_program(&env, None, None), PathBuf::from("/srv/formularly"));

        let dir = std::env::temp_dir().join(format!("formularly-server-bin-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let name = if cfg!(windows) { "formularly.exe" } else { "formularly" };
        let sibling = dir.join(name);
        std::fs::write(&sibling, b"").unwrap();
        let resolved = resolve_server_program(&BTreeMap::new(), Some(&dir.join("formularly-desktop")), None);
        assert_eq!(resolved, sibling);
        let _ = std::fs::remove_dir_all(&dir);

        assert_eq!(resolve_server_program(&BTreeMap::new(), None, None), PathBuf::from(name));
    }

    #[test]
    fn command_lines_quote_arguments_and_env_durations_parse() {
        let spec = ServerSpec {
            program: PathBuf::from("/opt/Formularly App/formularly"),
            args: vec!["serve".into(), "--host".into(), "127.0.0.1".into()],
            url: "http://127.0.0.1:8000/".into(),
            host: "127.0.0.1".into(),
            port: 8000,
            desktop_channel: None,
        };
        assert_eq!(
            spec.command_line(),
            "'/opt/Formularly App/formularly' serve --host 127.0.0.1"
        );
        let mut env = Env::new();
        env.insert("FORMULARLY_STARTUP_TIMEOUT".into(), "2.5".into());
        assert_eq!(env_duration(&env, "FORMULARLY_STARTUP_TIMEOUT", Duration::from_secs(30)), Duration::from_millis(2500));
        env.insert("FORMULARLY_STARTUP_TIMEOUT".into(), "nonsense".into());
        assert_eq!(env_duration(&env, "FORMULARLY_STARTUP_TIMEOUT", Duration::from_secs(30)), Duration::from_secs(30));
    }

    #[cfg(unix)]
    #[test]
    fn command_launcher_starts_and_stops_a_real_process() {
        let launcher = CommandLauncher;
        let spec = ServerSpec {
            program: PathBuf::from("/bin/sh"),
            args: vec!["-c".into(), "sleep 30".into()],
            url: "http://127.0.0.1:8000/".into(),
            host: "127.0.0.1".into(),
            port: 8000,
            desktop_channel: None,
        };
        let mut handle = launcher.launch(&spec).unwrap();
        assert!(handle.is_running());
        handle.stop().unwrap();
        assert!(!handle.is_running());
    }

    #[test]
    fn command_launcher_reports_missing_program() {
        let launcher = CommandLauncher;
        let spec = ServerSpec {
            program: PathBuf::from("/nonexistent/formularly-definitely-missing"),
            args: vec!["serve".into()],
            url: "http://127.0.0.1:8000/".into(),
            host: "127.0.0.1".into(),
            port: 8000,
            desktop_channel: None,
        };
        let error = match launcher.launch(&spec) {
            Ok(_) => panic!("launching a missing program must fail"),
            Err(error) => error,
        };
        assert!(error.starts_with("Could not start the server"), "{error}");
    }

    #[cfg(unix)]
    #[test]
    fn command_launcher_passes_the_desktop_channel_to_the_service() {
        use std::os::unix::fs::PermissionsExt;
        let dir = std::env::temp_dir().join(format!("formularly-server-channel-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let script = dir.join("print-channel");
        let log = dir.join("channel.txt");
        std::fs::write(
            &script,
            format!("#!/bin/sh\nprintf '%s' \"$FORMULARLY_DESKTOP_CHANNEL\" > '{}'\n", log.display()),
        )
        .unwrap();
        std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o755)).unwrap();
        let channel = dir.join("desktop-instance.json");
        let spec = ServerSpec {
            program: script,
            args: Vec::new(),
            url: "http://127.0.0.1:8000/".into(),
            host: "127.0.0.1".into(),
            port: 8000,
            desktop_channel: Some(channel.clone()),
        };
        let mut handle = CommandLauncher.launch(&spec).unwrap();
        let deadline = Instant::now() + Duration::from_secs(5);
        let mut content = String::new();
        while Instant::now() < deadline {
            content = std::fs::read_to_string(&log).unwrap_or_default();
            if !content.is_empty() {
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(content, channel.to_string_lossy());
        let _ = handle.stop();
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn command_launcher_without_a_channel_leaves_the_variable_unset() {
        use std::os::unix::fs::PermissionsExt;
        let dir = std::env::temp_dir().join(format!("formularly-server-nochannel-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let script = dir.join("print-channel");
        let log = dir.join("channel.txt");
        std::fs::write(
            &script,
            format!("#!/bin/sh\nprintf '%s' \"${{FORMULARLY_DESKTOP_CHANNEL:-none}}\" > '{}'\n", log.display()),
        )
        .unwrap();
        std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o755)).unwrap();
        let spec = ServerSpec {
            program: script,
            args: Vec::new(),
            url: "http://127.0.0.1:8000/".into(),
            host: "127.0.0.1".into(),
            port: 8000,
            desktop_channel: None,
        };
        let mut handle = CommandLauncher.launch(&spec).unwrap();
        let deadline = Instant::now() + Duration::from_secs(5);
        let mut content = String::new();
        while Instant::now() < deadline {
            content = std::fs::read_to_string(&log).unwrap_or_default();
            if !content.is_empty() {
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(content, "none");
        let _ = handle.stop();
        let _ = std::fs::remove_dir_all(&dir);
    }
}
