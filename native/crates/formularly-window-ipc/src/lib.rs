//! The single-window-host record, loopback control protocol and launch helpers
//! shared by the Formularly command line, the desktop shell and the window
//! host process.
//!
//! One window host process owns every native Formularly window for a user
//! session. It listens on a loopback port with a random secret, writes the
//! port, secret and page address into `window-host.json` in the runtime
//! folder and removes the record when the last window closes. Other programs
//! (the `formularly` command, the desktop shell) read that record, send one
//! line of JSON and ask the host to focus a window, load a page in the
//! existing window or create another window. When no host is running they
//! start the `formularly-window` program beside the current executable and
//! wait until it reports ready.

use serde::{Deserialize, Serialize};
use std::ffi::OsString;
use std::fs::{self, OpenOptions};
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const WINDOW_PROGRAM: &str = "formularly-window";
pub const WINDOW_RECORD_FILE: &str = "window-host.json";
pub const WINDOW_LOCK_FILE: &str = "window-host.lock";
pub const WINDOW_ERROR_FILE: &str = "window-host-error.txt";
pub const INSTANCE_FILE: &str = "instance.json";
pub const SERVICE_NAME: &str = "formularly-window-host";
pub const RECORD_VERSION: u32 = 1;
pub const PROTOCOL_VERSION: u32 = 1;
pub const DEFAULT_TITLE: &str = "Formularly — Mathematical Equation Editor";
pub const DEFAULT_WIDTH: u32 = 1560;
pub const DEFAULT_HEIGHT: u32 = 1000;
pub const DEFAULT_MIN_WIDTH: u32 = 1000;
pub const DEFAULT_MIN_HEIGHT: u32 = 680;
pub const READY_TIMEOUT: Duration = Duration::from_secs(15);
pub const REQUEST_TIMEOUT: Duration = Duration::from_secs(4);
pub const CONNECT_TIMEOUT: Duration = Duration::from_secs(2);
pub const MAX_CONTROL_BYTES: usize = 131_072;
pub const STARTUP_FAILURE_EXIT_CODE: i32 = 69;

/// How the window host should treat an incoming page address.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum WindowAction {
    /// Show the address in the existing window when one is open, otherwise
    /// create a window.
    Open,
    /// Always create another native window for the address.
    OpenNew,
    /// Bring the existing window forward; create one when none is open.
    Focus,
    /// Report whether the host is alive.
    Ping,
    /// Close every window and stop the host.
    Exit,
}

/// One request sent to the window host. The `secret` field is filled from the
/// host record by [`send_control`] and is never stored anywhere else.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ControlRequest {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub secret: Option<String>,
    pub action: WindowAction,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub url: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub title: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub width: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub height: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub min_width: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub min_height: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub shutdown_on_exit: Option<bool>,
}

impl ControlRequest {
    pub fn action(action: WindowAction) -> Self {
        ControlRequest {
            secret: None,
            action,
            url: None,
            title: None,
            width: None,
            height: None,
            min_width: None,
            min_height: None,
            shutdown_on_exit: None,
        }
    }

    pub fn open(url: impl Into<String>, reuse_existing: bool) -> Self {
        let mut request = ControlRequest::action(if reuse_existing { WindowAction::Open } else { WindowAction::OpenNew });
        request.url = Some(url.into());
        request
    }

    pub fn focus(url: impl Into<String>) -> Self {
        let mut request = ControlRequest::action(WindowAction::Focus);
        request.url = Some(url.into());
        request
    }

    pub fn with_title(mut self, title: impl Into<String>) -> Self {
        self.title = Some(title.into());
        self
    }

    pub fn with_size(mut self, width: u32, height: u32) -> Self {
        self.width = Some(width);
        self.height = Some(height);
        self
    }

    pub fn with_min_size(mut self, width: u32, height: u32) -> Self {
        self.min_width = Some(width);
        self.min_height = Some(height);
        self
    }

    pub fn with_shutdown_on_exit(mut self, shutdown: bool) -> Self {
        self.shutdown_on_exit = Some(shutdown);
        self
    }
}

/// Answer from the window host.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ControlResponse {
    pub ok: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub opened: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub window_id: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

impl ControlResponse {
    pub fn ok(opened: &str) -> Self {
        ControlResponse { ok: true, opened: Some(opened.to_string()), window_id: None, error: None }
    }

    pub fn ok_with_window(opened: &str, window_id: u64) -> Self {
        ControlResponse { ok: true, opened: Some(opened.to_string()), window_id: Some(window_id), error: None }
    }

    pub fn error(message: impl Into<String>) -> Self {
        ControlResponse { ok: false, opened: None, window_id: None, error: Some(message.into()) }
    }
}

/// The address and secret of the running window host.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct WindowHostRecord {
    pub version: u32,
    pub service: String,
    pub protocol: u32,
    pub pid: u32,
    pub port: u16,
    pub secret: String,
    pub base_url: String,
    pub started: u64,
    pub app_version: String,
}

impl WindowHostRecord {
    pub fn new(port: u16, secret: String, base_url: String) -> Self {
        WindowHostRecord {
            version: RECORD_VERSION,
            service: SERVICE_NAME.to_string(),
            protocol: PROTOCOL_VERSION,
            pid: std::process::id(),
            port,
            secret,
            base_url,
            started: SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0),
            app_version: formularly_core::PRODUCT_VERSION.to_string(),
        }
    }

    pub fn address(&self) -> SocketAddr {
        SocketAddr::from(([127, 0, 0, 1], self.port))
    }
}

/// Error from a control request to a window host.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum WindowClientError {
    /// No window host is running (no record, a stale record or a dead port).
    NotRunning,
    /// A host answered, but the request failed.
    Failed(String),
}

impl WindowClientError {
    pub fn message(&self) -> String {
        match self {
            WindowClientError::NotRunning => "the Formularly window host is not running".to_string(),
            WindowClientError::Failed(message) => message.clone(),
        }
    }
}

/// The arguments that start one window host process.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HostInvocation {
    pub state_dir: PathBuf,
    pub request: ControlRequest,
}

pub fn record_path(runtime_dir: &Path) -> PathBuf {
    runtime_dir.join(WINDOW_RECORD_FILE)
}

pub fn lock_path(runtime_dir: &Path) -> PathBuf {
    runtime_dir.join(WINDOW_LOCK_FILE)
}

pub fn error_path(runtime_dir: &Path) -> PathBuf {
    runtime_dir.join(WINDOW_ERROR_FILE)
}

pub fn new_secret() -> Result<String, String> {
    use base64::Engine as _;
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|e| format!("Could not read random bytes: {e}"))?;
    Ok(base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(bytes))
}

#[cfg(unix)]
fn create_private_dir(dir: &Path) -> io::Result<()> {
    fs::create_dir_all(dir)?;
    use std::os::unix::fs::PermissionsExt;
    let _ = fs::set_permissions(dir, fs::Permissions::from_mode(0o700));
    Ok(())
}

#[cfg(not(unix))]
fn create_private_dir(dir: &Path) -> io::Result<()> {
    fs::create_dir_all(dir)
}

fn atomic_write_private(path: &Path, data: &[u8]) -> io::Result<()> {
    if let Some(parent) = path.parent() {
        create_private_dir(parent)?;
    }
    let mut suffix = [0u8; 6];
    let _ = getrandom::getrandom(&mut suffix);
    let name = format!(
        ".{}.{}.{}.tmp",
        path.file_name().and_then(|n| n.to_str()).unwrap_or("formularly"),
        std::process::id(),
        suffix.iter().map(|b| format!("{b:02x}")).collect::<String>()
    );
    let temp = path.with_file_name(name);
    fs::write(&temp, data)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&temp, fs::Permissions::from_mode(0o600));
    }
    match fs::rename(&temp, path) {
        Ok(()) => Ok(()),
        Err(error) => {
            let _ = fs::remove_file(&temp);
            Err(error)
        }
    }
}

/// Read a window-host record. Missing files are `Ok(None)`; malformed or
/// foreign records are errors so a caller can replace them.
pub fn read_record(path: &Path) -> Result<Option<WindowHostRecord>, String> {
    let text = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(format!("Could not read the window host record: {error}")),
    };
    let record: WindowHostRecord =
        serde_json::from_str(&text).map_err(|error| format!("The window host record is not valid JSON: {error}"))?;
    if record.service != SERVICE_NAME {
        return Err("The window host record belongs to another program.".to_string());
    }
    if record.protocol != PROTOCOL_VERSION || record.version != RECORD_VERSION {
        return Err("The window host record uses another protocol version.".to_string());
    }
    if record.secret.is_empty() || record.port == 0 || !record.base_url.starts_with("http") {
        return Err("The window host record is incomplete.".to_string());
    }
    Ok(Some(record))
}

pub fn write_record(path: &Path, record: &WindowHostRecord) -> Result<(), String> {
    let text = serde_json::to_string_pretty(record).map_err(|e| format!("Could not encode the window host record: {e}"))?;
    atomic_write_private(path, format!("{text}\n").as_bytes()).map_err(|e| format!("Could not write the window host record: {e}"))
}

pub fn remove_record(path: &Path) {
    let _ = fs::remove_file(path);
}

/// Remove a record left behind by a host that is no longer running. Returns
/// true when a stale record was removed.
pub fn clean_stale_record(runtime_dir: &Path) -> bool {
    let lock_path = lock_path(runtime_dir);
    if let Some(parent) = lock_path.parent() {
        let _ = create_private_dir(parent);
    }
    let Ok(file) = OpenOptions::new().read(true).write(true).create(true).truncate(false).open(&lock_path) else {
        return false;
    };
    if file.try_lock().is_err() {
        return false;
    }
    let record = record_path(runtime_dir);
    let existed = record.exists() || error_path(runtime_dir).exists();
    let _ = fs::remove_file(&record);
    let _ = fs::remove_file(error_path(runtime_dir));
    drop(file);
    existed
}

#[cfg(windows)]
const EXE_SUFFIX: &str = ".exe";
#[cfg(not(windows))]
const EXE_SUFFIX: &str = "";

fn is_executable_file(path: &Path) -> bool {
    if !path.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        path.metadata().map(|meta| meta.permissions().mode() & 0o111 != 0).unwrap_or(false)
    }
    #[cfg(not(unix))]
    {
        true
    }
}

/// Candidate paths for the window host program, in order. `override_value`
/// (the `FORMULARLY_WINDOW_BINARY` setting) replaces the sibling lookup.
pub fn window_program_candidates(current_exe: Option<&Path>, override_value: Option<&str>) -> Vec<PathBuf> {
    if let Some(value) = override_value.map(str::trim).filter(|value| !value.is_empty()) {
        return vec![PathBuf::from(value)];
    }
    let Some(exe) = current_exe else { return Vec::new() };
    let Some(dir) = exe.parent() else { return Vec::new() };
    let mut candidates = Vec::new();
    let sibling = dir.join(format!("{WINDOW_PROGRAM}{EXE_SUFFIX}"));
    candidates.push(sibling);
    if cfg!(windows) {
        candidates.push(dir.join(WINDOW_PROGRAM));
    }
    candidates
}

/// First executable window host program candidate.
pub fn find_window_program(current_exe: Option<&Path>, override_value: Option<&str>) -> Option<PathBuf> {
    window_program_candidates(current_exe, override_value)
        .into_iter()
        .find(|candidate| is_executable_file(candidate))
}

/// Build the argument list that starts a window host process.
pub fn build_host_args(runtime_dir: &Path, request: &ControlRequest) -> Vec<String> {
    let mut args: Vec<String> = Vec::new();
    args.push("--state-dir".to_string());
    args.push(runtime_dir.to_string_lossy().to_string());
    args.push("--action".to_string());
    args.push(match request.action {
        WindowAction::Open => "open".to_string(),
        WindowAction::OpenNew => "open-new".to_string(),
        WindowAction::Focus => "focus".to_string(),
        WindowAction::Ping => "ping".to_string(),
        WindowAction::Exit => "exit".to_string(),
    });
    if let Some(url) = &request.url {
        args.push("--url".to_string());
        args.push(url.clone());
    }
    if let Some(title) = &request.title {
        args.push("--title".to_string());
        args.push(title.clone());
    }
    if let Some(width) = request.width {
        args.push("--width".to_string());
        args.push(width.to_string());
    }
    if let Some(height) = request.height {
        args.push("--height".to_string());
        args.push(height.to_string());
    }
    if let Some(min_width) = request.min_width {
        args.push("--min-width".to_string());
        args.push(min_width.to_string());
    }
    if let Some(min_height) = request.min_height {
        args.push("--min-height".to_string());
        args.push(min_height.to_string());
    }
    if request.shutdown_on_exit == Some(true) {
        args.push("--shutdown-on-exit".to_string());
    }
    args
}

fn parse_u32_option(name: &str, value: &str) -> Result<u32, String> {
    let parsed: u32 = value
        .trim()
        .parse()
        .map_err(|_| format!("window host: {name} must be a number, got {value:?}"))?;
    if parsed == 0 {
        return Err(format!("window host: {name} must be greater than zero"));
    }
    Ok(parsed)
}

/// Parse the window host command line built by [`build_host_args`].
pub fn parse_host_args(args: &[String]) -> Result<HostInvocation, String> {
    let mut state_dir: Option<PathBuf> = None;
    let mut request = ControlRequest::action(WindowAction::Open);
    let mut index = 0;
    while index < args.len() {
        let arg = args[index].as_str();
        let (name, inline) = match arg.split_once('=') {
            Some((name, value)) if name.starts_with("--") => (name, Some(value)),
            _ => (arg, None),
        };
        let mut take_value = |option: &str| -> Result<String, String> {
            if let Some(value) = inline {
                return Ok(value.to_string());
            }
            index += 1;
            args.get(index)
                .cloned()
                .ok_or_else(|| format!("window host: {option} needs a value"))
        };
        match name {
            "--state-dir" => state_dir = Some(PathBuf::from(take_value("--state-dir")?)),
            "--url" => request.url = Some(take_value("--url")?),
            "--title" => request.title = Some(take_value("--title")?),
            "--width" => request.width = Some(parse_u32_option("--width", &take_value("--width")?)?),
            "--height" => request.height = Some(parse_u32_option("--height", &take_value("--height")?)?),
            "--min-width" => request.min_width = Some(parse_u32_option("--min-width", &take_value("--min-width")?)?),
            "--min-height" => request.min_height = Some(parse_u32_option("--min-height", &take_value("--min-height")?)?),
            "--shutdown-on-exit" => request.shutdown_on_exit = Some(true),
            "--action" => {
                let value = take_value("--action")?;
                request.action = match value.as_str() {
                    "open" => WindowAction::Open,
                    "open-new" => WindowAction::OpenNew,
                    "focus" => WindowAction::Focus,
                    "ping" => WindowAction::Ping,
                    "exit" => WindowAction::Exit,
                    other => return Err(format!("window host: unknown action {other:?}")),
                };
            }
            other => return Err(format!("window host: unrecognized option {other:?}")),
        }
        index += 1;
    }
    let state_dir = state_dir.ok_or_else(|| "window host: --state-dir is required".to_string())?;
    if matches!(request.action, WindowAction::Open | WindowAction::OpenNew | WindowAction::Focus)
        && request.url.as_deref().map(str::trim).unwrap_or("").is_empty()
    {
        return Err("window host: --url is required".to_string());
    }
    Ok(HostInvocation { state_dir, request })
}

fn connect(address: SocketAddr, timeout: Duration) -> io::Result<TcpStream> {
    let deadline = Instant::now() + timeout;
    loop {
        match TcpStream::connect_timeout(&address, timeout.min(Duration::from_millis(800))) {
            Ok(stream) => return Ok(stream),
            Err(error) => {
                if Instant::now() >= deadline {
                    return Err(error);
                }
            }
        }
        std::thread::sleep(Duration::from_millis(40));
    }
}

fn read_line_limited(stream: &mut TcpStream, limit: usize) -> io::Result<String> {
    let mut bytes = Vec::new();
    let mut chunk = [0u8; 1024];
    loop {
        let count = stream.read(&mut chunk)?;
        if count == 0 {
            break;
        }
        bytes.extend_from_slice(&chunk[..count]);
        if bytes.len() > limit {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "the window host message is too large"));
        }
        if bytes.contains(&b'\n') {
            break;
        }
    }
    String::from_utf8(bytes).map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "the window host message is not UTF-8"))
}

/// Send one control request to the running window host. Adds the secret from
/// the host record before sending.
pub fn send_control(runtime_dir: &Path, request: &ControlRequest, timeout: Duration) -> Result<ControlResponse, WindowClientError> {
    let record = match read_record(&record_path(runtime_dir)) {
        Ok(Some(record)) => record,
        Ok(None) => return Err(WindowClientError::NotRunning),
        Err(_) => return Err(WindowClientError::NotRunning),
    };
    let mut stream = connect(record.address(), timeout.min(CONNECT_TIMEOUT)).map_err(|_| WindowClientError::NotRunning)?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let _ = stream.set_nodelay(true);
    let mut outgoing = request.clone();
    outgoing.secret = Some(record.secret.clone());
    let mut line = serde_json::to_string(&outgoing)
        .map_err(|e| WindowClientError::Failed(format!("Could not encode the window request: {e}")))?;
    line.push('\n');
    stream
        .write_all(line.as_bytes())
        .and_then(|_| stream.flush())
        .map_err(|e| WindowClientError::Failed(format!("Could not talk to the Formularly window: {e}")))?;
    let response_line = read_line_limited(&mut stream, MAX_CONTROL_BYTES)
        .map_err(|e| WindowClientError::Failed(format!("The Formularly window did not answer: {e}")))?;
    let response: ControlResponse = serde_json::from_str(response_line.trim())
        .map_err(|e| WindowClientError::Failed(format!("The Formularly window sent an invalid answer: {e}")))?;
    if response.ok {
        Ok(response)
    } else {
        Err(WindowClientError::Failed(
            response.error.clone().unwrap_or_else(|| "The Formularly window refused the request.".to_string()),
        ))
    }
}

/// Read the local service instance record and ask it to stop. Only plain HTTP
/// records are handled here; HTTPS instances stop through their idle timer.
pub fn shutdown_local_server(runtime_dir: &Path) -> bool {
    let path = runtime_dir.join(INSTANCE_FILE);
    let Ok(text) = fs::read_to_string(path) else { return false };
    let Ok(value) = serde_json::from_str::<serde_json::Value>(&text) else { return false };
    let scheme = value.get("scheme").and_then(|v| v.as_str()).unwrap_or("http");
    if scheme != "http" {
        return false;
    }
    let host = value.get("host").and_then(|v| v.as_str()).unwrap_or("127.0.0.1");
    let Some(port) = value.get("port").and_then(|v| v.as_u64()).and_then(|p| u16::try_from(p).ok()) else {
        return false;
    };
    let Some(token) = value.get("token").and_then(|v| v.as_str()) else { return false };
    let connect_host = if host == "0.0.0.0" || host == "::" { "127.0.0.1" } else { host };
    let address_text = if connect_host.contains(':') && !connect_host.starts_with('[') {
        format!("[{connect_host}]:{port}")
    } else {
        format!("{connect_host}:{port}")
    };
    let Ok(address) = address_text.parse::<SocketAddr>() else { return false };
    let Ok(mut stream) = connect(address, Duration::from_secs(2)) else { return false };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
    let request = format!(
        "POST /api/shutdown HTTP/1.1\r\nHost: {host}:{port}\r\nAuthorization: Bearer {token}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut response = Vec::new();
    let mut chunk = [0u8; 512];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(count) => {
                response.extend_from_slice(&chunk[..count]);
                if response.len() > 16_384 {
                    break;
                }
                if response.windows(4).any(|w| w == b"\r\n\r\n") {
                    let text = String::from_utf8_lossy(&response);
                    if text.contains("\"ok\":true") || text.starts_with("HTTP/1.1 200") || text.starts_with("HTTP/1.0 200") {
                        break;
                    }
                }
            }
            Err(_) => break,
        }
    }
    let text = String::from_utf8_lossy(&response);
    text.starts_with("HTTP/1.1 200") || text.starts_with("HTTP/1.0 200") || text.contains("\"ok\":true")
}

/// Start a window host process and wait until it reports ready.
fn spawn_host(
    program: &Path,
    runtime_dir: &Path,
    request: &ControlRequest,
    wait_timeout: Duration,
) -> Result<Option<Child>, String> {
    let error_file = error_path(runtime_dir);
    let _ = fs::remove_file(&error_file);
    let mut command = Command::new(program);
    command
        .args(build_host_args(runtime_dir, request))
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
    let mut child = command
        .spawn()
        .map_err(|error| format!("Formularly could not start {}: {error}", program.display()))?;

    let deadline = Instant::now() + wait_timeout;
    loop {
        if let Ok(Some(status)) = child.try_wait() {
            // A host that was already starting may have handled the request
            // and exited cleanly; otherwise report its error.
            if status.success() {
                if let Ok(response) = send_control(runtime_dir, &ControlRequest::action(WindowAction::Ping), Duration::from_secs(1)) {
                    if response.ok {
                        return Ok(None);
                    }
                }
            }
            let detail = fs::read_to_string(&error_file).ok().map(|text| text.trim().to_string()).filter(|text| !text.is_empty());
            let message = match detail {
                Some(detail) => detail,
                None => format!(
                    "The Formularly window program stopped during startup (exit code {}).",
                    status.code().map(|code| code.to_string()).unwrap_or_else(|| "unknown".to_string())
                ),
            };
            return Err(message);
        }
        if let Ok(Some(record)) = read_record(&record_path(runtime_dir)) {
            let _ = record;
            if let Ok(response) = send_control(runtime_dir, &ControlRequest::action(WindowAction::Ping), Duration::from_secs(1)) {
                if response.ok {
                    return Ok(Some(child));
                }
            }
        }
        if Instant::now() >= deadline {
            let _ = child.kill();
            let _ = child.wait();
            let detail = fs::read_to_string(&error_file).ok().map(|text| text.trim().to_string()).filter(|text| !text.is_empty());
            let message = detail.unwrap_or_else(|| {
                format!(
                    "The Formularly window did not start within {} seconds.",
                    wait_timeout.as_secs()
                )
            });
            return Err(message);
        }
        std::thread::sleep(Duration::from_millis(40));
    }
}

/// A window host that answered or started for a request.
#[derive(Debug)]
pub struct LaunchedWindow {
    /// The spawned host process when this call started it. Callers that own
    /// the service can wait for it to exit; callers that only open a window
    /// can drop it and leave the host running.
    pub child: Option<Child>,
    pub response: ControlResponse,
    pub program: Option<PathBuf>,
}

/// Ask the running window host to handle `request`, starting the host when
/// none is running. Returns an explicit error message when no native window
/// can be shown; it never opens a browser.
pub fn open_window(
    runtime_dir: &Path,
    current_exe: Option<&Path>,
    override_program: Option<&str>,
    request: ControlRequest,
    wait_timeout: Duration,
) -> Result<LaunchedWindow, String> {
    if let Some(value) = override_program.map(str::trim).filter(|value| !value.is_empty()) {
        let program = PathBuf::from(value);
        if !is_executable_file(&program) {
            return Err(format!(
                "The Formularly window program was not found at {} (from FORMULARLY_WINDOW_BINARY).",
                program.display()
            ));
        }
    }
    match send_control(runtime_dir, &request, REQUEST_TIMEOUT) {
        Ok(response) => {
            return Ok(LaunchedWindow { child: None, response, program: None });
        }
        Err(WindowClientError::Failed(message)) => return Err(message),
        Err(WindowClientError::NotRunning) => {}
    }
    clean_stale_record(runtime_dir);
    let program = find_window_program(current_exe, override_program).ok_or_else(|| {
        let expected = window_program_candidates(current_exe, None)
            .first()
            .map(|path| path.display().to_string())
            .unwrap_or_else(|| WINDOW_PROGRAM.to_string());
        format!(
            "Formularly could not open its window because the window program is missing (expected {expected}). Reinstall Formularly or build the complete workspace."
        )
    })?;
    let child = spawn_host(&program, runtime_dir, &request, wait_timeout)?;
    Ok(LaunchedWindow {
        child,
        response: ControlResponse::ok(match request.action {
            WindowAction::Open => "opened",
            WindowAction::OpenNew => "opened",
            WindowAction::Focus => "focused",
            WindowAction::Ping => "pong",
            WindowAction::Exit => "exiting",
        }),
        program: Some(program),
    })
}

/// Convert host invocation arguments to `OsString` for tests and callers that
/// build a command line directly.
pub fn host_args_os(runtime_dir: &Path, request: &ControlRequest) -> Vec<OsString> {
    build_host_args(runtime_dir, request).into_iter().map(OsString::from).collect()
}

/// The platform name used by the JavaScript bridge.
pub fn platform_name() -> &'static str {
    if cfg!(target_os = "windows") {
        "windows"
    } else if cfg!(target_os = "macos") {
        "macos"
    } else {
        "linux"
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;
    use std::sync::mpsc;

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("formularly-window-ipc-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn builds_and_parses_host_arguments() {
        let dir = PathBuf::from("/tmp/formularly runtime");
        let request = ControlRequest::open("http://127.0.0.1:8123/#open=fq1.a.b", false)
            .with_title("Formularly — Test")
            .with_size(1200, 800)
            .with_min_size(640, 480)
            .with_shutdown_on_exit(true);
        let args = build_host_args(&dir, &request);
        assert_eq!(args[0], "--state-dir");
        assert!(args.contains(&"--url".to_string()));
        assert!(args.contains(&"http://127.0.0.1:8123/#open=fq1.a.b".to_string()));
        let parsed = parse_host_args(&args).unwrap();
        assert_eq!(parsed.state_dir, dir);
        assert_eq!(parsed.request.action, WindowAction::OpenNew);
        assert_eq!(parsed.request.url.as_deref(), Some("http://127.0.0.1:8123/#open=fq1.a.b"));
        assert_eq!(parsed.request.title.as_deref(), Some("Formularly — Test"));
        assert_eq!(parsed.request.width, Some(1200));
        assert_eq!(parsed.request.height, Some(800));
        assert_eq!(parsed.request.min_width, Some(640));
        assert_eq!(parsed.request.min_height, Some(480));
        assert_eq!(parsed.request.shutdown_on_exit, Some(true));

        let focus = build_host_args(&dir, &ControlRequest::focus("http://127.0.0.1:8000/"));
        let parsed = parse_host_args(&focus).unwrap();
        assert_eq!(parsed.request.action, WindowAction::Focus);
        assert_eq!(parse_host_args(&["--state-dir=/x".into(), "--action".into(), "open".into(), "--url".into(), "http://127.0.0.1:1/".into()]).unwrap().state_dir, PathBuf::from("/x"));
        assert!(parse_host_args(&[]).unwrap_err().contains("--state-dir"));
        assert!(parse_host_args(&["--state-dir".into(), "/x".into(), "--action".into(), "open".into()]).unwrap_err().contains("--url"));
        assert!(parse_host_args(&["--state-dir".into(), "/x".into(), "--width".into(), "0".into(), "--action".into(), "open".into(), "--url".into(), "http://127.0.0.1/".into()]).unwrap_err().contains("greater than zero"));
        assert!(parse_host_args(&["--bogus".into()]).unwrap_err().contains("unrecognized"));
    }

    #[test]
    fn finds_sibling_and_override_window_program() {
        let dir = temp_dir("program");
        let bin = dir.join(format!("formularly{EXE_SUFFIX}"));
        fs::write(&bin, b"bin").unwrap();
        let exe = dir.join(format!("formularly{EXE_SUFFIX}"));
        let _ = fs::write(&exe, b"bin").unwrap();
        let candidate = window_program_candidates(Some(&exe), None);
        assert_eq!(candidate[0], dir.join(format!("{WINDOW_PROGRAM}{EXE_SUFFIX}")));
        assert_eq!(find_window_program(Some(&exe), None), None);
        let window = dir.join(format!("{WINDOW_PROGRAM}{EXE_SUFFIX}"));
        fs::write(&window, b"window").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&window, fs::Permissions::from_mode(0o755)).unwrap();
        }
        assert_eq!(find_window_program(Some(&exe), None), Some(window.clone()));
        let other = dir.join("custom-window");
        fs::write(&other, b"window").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&other, fs::Permissions::from_mode(0o755)).unwrap();
        }
        assert_eq!(find_window_program(Some(&exe), Some(other.to_str().unwrap())), Some(other));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn reads_writes_and_rejects_records() {
        let dir = temp_dir("record");
        let path = record_path(&dir);
        assert_eq!(read_record(&path).unwrap(), None);
        let record = WindowHostRecord::new(8123, new_secret().unwrap(), "http://127.0.0.1:8000/".into());
        write_record(&path, &record).unwrap();
        assert_eq!(read_record(&path).unwrap(), Some(record.clone()));
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        }
        fs::write(&path, "{\"service\":\"other\"}").unwrap();
        assert!(read_record(&path).is_err());
        fs::write(&path, "not json").unwrap();
        assert!(read_record(&path).is_err());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn sends_the_request_with_the_record_secret() {
        let dir = temp_dir("send");
        let secret = new_secret().unwrap();
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let record = WindowHostRecord::new(port, secret.clone(), "http://127.0.0.1:8000/".into());
        write_record(&record_path(&dir), &record).unwrap();
        let (tx, rx) = mpsc::channel();
        let handle = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let line = read_line_limited(&mut stream, MAX_CONTROL_BYTES).unwrap();
            let request: ControlRequest = serde_json::from_str(line.trim()).unwrap();
            tx.send(request.clone()).unwrap();
            let response = ControlResponse::ok_with_window("created", 7);
            let mut out = serde_json::to_string(&response).unwrap();
            out.push('\n');
            stream.write_all(out.as_bytes()).unwrap();
        });
        let request = ControlRequest::open("http://127.0.0.1:8000/#open=fq1.a.b", true).with_title("Formularly");
        let response = send_control(&dir, &request, Duration::from_secs(2)).unwrap();
        assert_eq!(response, ControlResponse::ok_with_window("created", 7));
        let received = rx.recv_timeout(Duration::from_secs(2)).unwrap();
        assert_eq!(received.secret.as_deref(), Some(secret.as_str()));
        assert_eq!(received.action, WindowAction::Open);
        assert_eq!(received.url.as_deref(), Some("http://127.0.0.1:8000/#open=fq1.a.b"));
        assert_eq!(received.title.as_deref(), Some("Formularly"));
        handle.join().unwrap();
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn reports_no_host_for_missing_or_stale_records() {
        let dir = temp_dir("stale");
        assert_eq!(send_control(&dir, &ControlRequest::action(WindowAction::Ping), Duration::from_millis(100)), Err(WindowClientError::NotRunning));
        let record = WindowHostRecord::new(1, new_secret().unwrap(), "http://127.0.0.1:8000/".into());
        write_record(&record_path(&dir), &record).unwrap();
        assert_eq!(send_control(&dir, &ControlRequest::action(WindowAction::Ping), Duration::from_millis(100)), Err(WindowClientError::NotRunning));
        assert!(clean_stale_record(&dir));
        assert!(!record_path(&dir).exists());
        assert!(!clean_stale_record(&dir));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn open_window_uses_a_running_host_without_spawning() {
        let dir = temp_dir("existing");
        let secret = new_secret().unwrap();
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        write_record(&record_path(&dir), &WindowHostRecord::new(port, secret.clone(), "http://127.0.0.1:8000/".into())).unwrap();
        let handle = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let line = read_line_limited(&mut stream, MAX_CONTROL_BYTES).unwrap();
            let request: ControlRequest = serde_json::from_str(line.trim()).unwrap();
            assert_eq!(request.action, WindowAction::OpenNew);
            assert_eq!(request.secret.as_deref(), Some(secret.as_str()));
            let mut out = serde_json::to_string(&ControlResponse::ok_with_window("created", 3)).unwrap();
            out.push('\n');
            stream.write_all(out.as_bytes()).unwrap();
        });
        let launched = open_window(
            &dir,
            None,
            None,
            ControlRequest::open("http://127.0.0.1:8000/", false),
            Duration::from_secs(2),
        )
        .unwrap();
        assert!(launched.child.is_none());
        assert_eq!(launched.response.opened.as_deref(), Some("created"));
        assert_eq!(launched.response.window_id, Some(3));
        handle.join().unwrap();
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn open_window_reports_a_missing_program_without_opening_a_browser() {
        let dir = temp_dir("missing");
        let error = open_window(
            &dir,
            None,
            Some("/nonexistent/formularly-window"),
            ControlRequest::open("http://127.0.0.1:8000/", false),
            Duration::from_secs(1),
        )
        .unwrap_err();
        assert!(error.contains("FORMULARLY_WINDOW_BINARY"), "{error}");
        let error = open_window(
            &dir,
            None,
            None,
            ControlRequest::open("http://127.0.0.1:8000/", false),
            Duration::from_secs(1),
        )
        .unwrap_err();
        assert!(error.contains("window program is missing"), "{error}");
        let _ = fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn open_window_propagates_the_startup_error_file() {
        use std::os::unix::fs::PermissionsExt;
        let dir = temp_dir("spawn-error");
        let fake = dir.join("formularly-window");
        let error_copy = dir.clone();
        fs::write(
            &fake,
            "#!/bin/sh\nprintf 'The system web view could not be created.' > \"$2/../window-host-error.txt\"\nexit 69\n",
        )
        .unwrap();
        // The fake receives --state-dir VALUE, so $1 is the option and $2 the
        // folder. Write the error next to it explicitly.
        fs::write(
            &fake,
            format!(
                "#!/bin/sh\nprintf 'The system web view could not be created.' > '{}'\nexit 69\n",
                error_path(&error_copy).display()
            ),
        )
        .unwrap();
        fs::set_permissions(&fake, fs::Permissions::from_mode(0o755)).unwrap();
        let error = open_window(
            &dir,
            None,
            Some(fake.to_str().unwrap()),
            ControlRequest::open("http://127.0.0.1:8000/", false),
            Duration::from_secs(2),
        )
        .unwrap_err();
        assert!(error.contains("web view could not be created"), "{error}");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn shutdown_local_server_posts_with_the_instance_token() {
        let dir = temp_dir("shutdown");
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        fs::write(
            dir.join(INSTANCE_FILE),
            serde_json::json!({"scheme":"http","host":"127.0.0.1","port":port,"token":"secret-token"}).to_string(),
        )
        .unwrap();
        let (tx, rx) = mpsc::channel();
        let handle = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut buffer = Vec::new();
            let mut chunk = [0u8; 512];
            loop {
                let count = stream.read(&mut chunk).unwrap();
                if count == 0 {
                    break;
                }
                buffer.extend_from_slice(&chunk[..count]);
                if buffer.windows(4).any(|w| w == b"\r\n\r\n") {
                    break;
                }
            }
            let text = String::from_utf8_lossy(&buffer).to_string();
            tx.send(text).unwrap();
            stream.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 11\r\nConnection: close\r\n\r\n{\"ok\":true}").unwrap();
        });
        assert!(shutdown_local_server(&dir));
        let request = rx.recv_timeout(Duration::from_secs(2)).unwrap();
        assert!(request.starts_with("POST /api/shutdown HTTP/1.1"), "{request}");
        assert!(request.contains("Authorization: Bearer secret-token"), "{request}");
        handle.join().unwrap();
        let _ = fs::remove_dir_all(&dir);
    }
}
