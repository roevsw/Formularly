//! Local web app and API server for the native application.
//!
//! Serves the editor in `app/`, the Office add-in pages in `office/` and the
//! data files, exposes JSON endpoints (`/api/health`, `/api/tools`,
//! `/api/tools/call`, `/api/export/*`), the authenticated hand-off API
//! (`/api/handoff/*`) and optionally MCP over HTTP on a second port.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::engine::{Engine, DEFAULT_DPI, DEFAULT_FONT_PT};
use crate::http::{read_request, HttpRequest, HttpResponse};
use crate::packages::{build_docx, build_pptx, validate_package, ExportEquation};
use crate::payload::{build_equation, build_equation_with_identity, build_equation_with_identity_and_preferences, build_equation_with_preferences, canonical_json, sha256_hex, EquationIdentity, EquationRequest};
use crate::paths;
use formularly_core::PRODUCT_VERSION;
use formularly_server::http as server_http;
use formularly_server::static_files::StaticSite;
use serde_json::{json, Value};
use sha2::Digest;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub const SERVE_HELP: &str = "\
Run the Formularly local web app and API server.

Usage:
  formularly serve [--host 127.0.0.1] [--port 8000] [--https] [--open] [--no-browser]

Options:
  --host HOST        address to bind (default: 127.0.0.1)
  --port N           port to listen on; 0 picks a free port (default: 8000)
  --https            serve HTTPS with the local development certificate
  --open             open the app in the default browser
  --app-window       with --open: open the app in Formularly's own native
                     window (WebView2, WKWebView or WebKitGTK)
  --no-browser       start without opening a browser window (the same as FORMULARLY_NO_BROWSER=1)
  --mcp-port N       also expose MCP over HTTP on this port
  --app-dir DIR      directory holding app/, office/ and data/
  --repo DIR         project directory holding manifests and assets
  --state-dir DIR    directory for the instance state file
  --new-instance     start a new server even when one is already running
  --quiet            suppress request logging and startup lines
  --exit-when-idle S stop after S seconds without any request (an open editor
                     page asks every few seconds, so the service lives as long
                     as a window is open)
  --selftest         run the built-in self-tests and exit
  --version          print the version and exit
";

static STOP_SIGNAL: AtomicBool = AtomicBool::new(false);
static SEED_COUNTER: AtomicU64 = AtomicU64::new(0);
/// Seconds since the Unix epoch of the last request this process received.
static LAST_ACTIVITY: AtomicU64 = AtomicU64::new(0);

fn epoch_secs() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

#[cfg(unix)]
extern "C" fn on_signal(_: libc::c_int) {
    STOP_SIGNAL.store(true, Ordering::SeqCst);
}

#[cfg(unix)]
pub fn install_signal_handlers() {
    unsafe {
        libc::signal(libc::SIGINT, on_signal as extern "C" fn(libc::c_int) as libc::sighandler_t);
        libc::signal(libc::SIGTERM, on_signal as extern "C" fn(libc::c_int) as libc::sighandler_t);
    }
}

#[cfg(not(unix))]
pub fn install_signal_handlers() {}

#[derive(Debug, Clone)]
pub struct ServeOptions {
    pub host: String,
    pub port: u16,
    pub https: bool,
    pub open_browser: bool,
    pub mcp_port: Option<u16>,
    pub quiet: bool,
    pub app_dir: Option<String>,
    pub repo_dir: Option<String>,
    pub state_dir: Option<String>,
    pub new_instance: bool,
    pub port_explicit: bool,
}

impl Default for ServeOptions {
    fn default() -> Self {
        ServeOptions {
            host: "127.0.0.1".to_string(),
            port: 8000,
            https: false,
            open_browser: false,
            mcp_port: None,
            quiet: false,
            app_dir: None,
            repo_dir: None,
            state_dir: None,
            new_instance: false,
            port_explicit: false,
        }
    }
}

/// One editing session offered to the application: the private directory the
/// OLE server prepared (`request.json`, `equation.eqe`, `preview.bin`) and the
/// window that claimed it.
#[derive(Debug, Clone)]
struct OleSessionRecord {
    id: String,
    dir: PathBuf,
    mode: String,
    title: String,
    equation_id: String,
    rev: u64,
    preview_kind: String,
    created_at: f64,
    claimed_by: Option<String>,
    /// True when the service created the session directory for an add-in edit
    /// request, so removing the session also removes that private directory.
    owned: bool,
}

/// A finished editing session kept long enough for the add-in to read its
/// result and replace the equation in the document.
#[derive(Debug, Clone)]
struct CompletedOleSession {
    id: String,
    dir: PathBuf,
    created_at: f64,
    owned: bool,
}

#[derive(Default)]
struct OleState {
    sessions: Vec<OleSessionRecord>,
    completed: Vec<CompletedOleSession>,
}

struct ServerContext {
    port: u16,
    scheme: String,
    site: StaticSite,
    instance_id: String,
    token: String,
    engine: Mutex<Option<Arc<Engine>>>,
    handoff: crate::handoff::HandoffContext,
    ole: Mutex<OleState>,
    open_api: formularly_server::OpenApi,
    /// Directory holding edit-session folders created for add-in requests.
    edit_root: PathBuf,
    /// Runtime folder shared with the window host and the desktop shell.
    runtime_dir: PathBuf,
}

impl ServerContext {
    fn engine(&self) -> CliResult<Arc<Engine>> {
        let mut slot = self
            .engine
            .lock()
            .map_err(|_| CliError::failure("engine lock poisoned"))?;
        if slot.is_none() {
            *slot = Some(Arc::new(Engine::new()?));
        }
        Ok(slot.as_ref().unwrap().clone())
    }
}

/// Running server handle used by the CLI and by the Office readiness check.
pub struct ServerHandle {
    pub host: String,
    pub port: u16,
    pub scheme: String,
    pub instance_id: String,
    pub token: String,
    stop: Arc<AtomicBool>,
    thread: Option<std::thread::JoinHandle<()>>,
    state_path: Option<PathBuf>,
    mcp_listener: Option<Arc<TcpListener>>,
    pub mcp_port: Option<u16>,
}

impl ServerHandle {
    pub fn url(&self) -> String {
        let host = if self.host.contains(':') && !self.host.starts_with('[') {
            format!("[{}]", self.host)
        } else {
            self.host.clone()
        };
        format!("{}://{}:{}/", self.scheme, host, self.port)
    }

    pub fn shutdown(mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
        if let Some(state_path) = &self.state_path {
            remove_instance_state(state_path, &self.instance_id, &self.token);
        }
        let _ = &self.mcp_listener;
    }
}

fn seed_bytes() -> [u8; 32] {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let counter = SEED_COUNTER.fetch_add(1, Ordering::SeqCst);
    let seed = format!(
        "{}:{}:{}:{}:{}",
        now.as_secs(),
        now.subsec_nanos(),
        std::process::id(),
        counter,
        now.as_nanos()
    );
    let digest = sha2::Sha256::digest(seed.as_bytes());
    let mut out = [0u8; 32];
    out.copy_from_slice(&digest);
    out
}

fn random_hex(bytes: usize) -> String {
    let seed = seed_bytes();
    let mut out = String::with_capacity(bytes * 2);
    for index in 0..bytes {
        out.push_str(&format!("{:02x}", seed[index % 32] ^ (index as u8).wrapping_mul(31)));
    }
    out
}

fn random_token() -> String {
    use base64::Engine as _;
    base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(seed_bytes())
}

fn now_epoch() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs_f64())
        .unwrap_or(0.0)
}

fn state_file(state_dir: &Path) -> PathBuf {
    state_dir.join("instance.json")
}

fn prepare_runtime_dir(state_dir: &Path) -> CliResult<()> {
    std::fs::create_dir_all(state_dir)
        .map_err(|error| CliError::failure(format!("cannot create {}: {error}", state_dir.display())))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(state_dir, std::fs::Permissions::from_mode(0o700));
    }
    Ok(())
}

fn write_instance_state(
    state_dir: &Path,
    instance_id: &str,
    host: &str,
    port: u16,
    scheme: &str,
    token: &str,
) -> CliResult<PathBuf> {
    prepare_runtime_dir(state_dir)?;
    let path = state_file(state_dir);
    let payload = json!({
        "format": "formularly-instance-v1",
        "instance_id": instance_id,
        "pid": std::process::id(),
        "host": host,
        "port": port,
        "scheme": scheme,
        "token": token,
        "version": PRODUCT_VERSION,
        "started_at": now_epoch(),
    });
    let data = serde_json::to_vec_pretty(&payload).unwrap_or_else(|_| b"{}".to_vec());
    let temp = state_dir.join(format!(".instance-{}.tmp", random_hex(4)));
    std::fs::write(&temp, &data)
        .map_err(|error| CliError::failure(format!("cannot write instance state: {error}")))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&temp, std::fs::Permissions::from_mode(0o600));
    }
    std::fs::rename(&temp, &path)
        .map_err(|error| CliError::failure(format!("cannot write instance state: {error}")))?;
    Ok(path)
}

fn remove_instance_state(path: &Path, instance_id: &str, token: &str) {
    let Ok(text) = std::fs::read_to_string(path) else { return };
    let Ok(value) = serde_json::from_str::<Value>(&text) else { return };
    if value.get("instance_id").and_then(Value::as_str) == Some(instance_id)
        && value.get("token").and_then(Value::as_str) == Some(token)
    {
        let _ = std::fs::remove_file(path);
    }
}

/// Instance state as recorded on disk.
#[derive(Debug, Clone)]
pub struct InstanceState {
    pub instance_id: String,
    pub pid: i64,
    pub host: String,
    pub port: u16,
    pub scheme: String,
    pub token: String,
    pub version: String,
}

impl InstanceState {
    pub fn base_url(&self) -> String {
        let host = if self.host.contains(':') && !self.host.starts_with('[') {
            format!("[{}]", self.host)
        } else {
            self.host.clone()
        };
        format!("{}://{}:{}", self.scheme, host, self.port)
    }
}

pub fn read_instance_state(state_dir: Option<&str>) -> Option<InstanceState> {
    let dir = paths::runtime_dir(state_dir);
    let path = state_file(&dir);
    let text = std::fs::read_to_string(&path).ok()?;
    let value: Value = serde_json::from_str(&text).ok()?;
    if value.get("format").and_then(Value::as_str) != Some("formularly-instance-v1") {
        return None;
    }
    let instance_id = value.get("instance_id").and_then(Value::as_str)?.to_string();
    let token = value.get("token").and_then(Value::as_str)?.to_string();
    let host = value.get("host").and_then(Value::as_str)?.to_string();
    let port = value.get("port").and_then(Value::as_u64)? as u16;
    let scheme = value.get("scheme").and_then(Value::as_str).unwrap_or("http").to_string();
    let pid = value.get("pid").and_then(Value::as_i64).unwrap_or(0);
    let version = value.get("version").and_then(Value::as_str).unwrap_or("").to_string();
    Some(InstanceState { instance_id, pid, host, port, scheme, token, version })
}

pub fn ping_instance(state: &InstanceState, timeout: Duration) -> bool {
    let url = format!("{}/api/handoff/ping", state.base_url());
    match crate::http::request("GET", &url, &[("Accept", "application/json")], &[], timeout) {
        Ok((200, _, body)) => serde_json::from_slice::<Value>(&body)
            .ok()
            .map(|value| {
                value.get("ok").and_then(Value::as_bool) == Some(true)
                    && value.get("instance_id").and_then(Value::as_str) == Some(state.instance_id.as_str())
            })
            .unwrap_or(false),
        _ => false,
    }
}

/// Find a live server instance, or return `None`.
pub fn discover_instance(state_dir: Option<&str>) -> Option<InstanceState> {
    let state = read_instance_state(state_dir)?;
    if ping_instance(&state, Duration::from_millis(800)) {
        Some(state)
    } else {
        None
    }
}

/// Adapt the local request to the shared static-site request type.
fn to_static_request(req: &HttpRequest) -> server_http::Request {
    let mut out = server_http::Request::new(&req.method, &req.target);
    out.path = req.path.clone();
    out.query = req.query.clone();
    for (name, value) in &req.headers {
        out.headers.append(name, value.clone());
    }
    out
}

/// Adapt a shared static-site response to the local response type.
fn from_static_response(response: server_http::Response) -> HttpResponse {
    let body = match response.body {
        server_http::Body::Bytes(bytes) => bytes,
        server_http::Body::Empty | server_http::Body::Stream(_) => Vec::new(),
    };
    let headers = response
        .headers
        .iter()
        .map(|(name, value)| (name.to_string(), value.to_string()))
        .collect();
    HttpResponse {
        status: response.status,
        headers,
        body,
    }
}

/// Adapt the local request to the shared open-API request type.
fn to_open_request(req: &HttpRequest) -> server_http::Request {
    let mut out = server_http::Request::new(&req.method, &req.target);
    out.path = req.path.clone();
    out.query = req.query.clone();
    for (name, value) in &req.headers {
        out.headers.append(name, value.clone());
    }
    out.body = req.body.clone();
    out
}

fn serve_static(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    from_static_response(ctx.site.serve(&to_static_request(req)))
}

/// Signed open-link API (`/api/open/*`): one-time tokens, opening mode and
/// the active equation. The handler performs its own origin, host and CORS
/// checks, including `OPTIONS` preflight requests.
fn handle_open(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    from_static_response(ctx.open_api.dispatch(&to_open_request(req)))
}

fn sanitize_filename(name: &str, extension: &str) -> String {
    let mut base: String = name
        .chars()
        .map(|ch| if ch.is_ascii_alphanumeric() || ch == '-' || ch == '_' || ch == ' ' { ch } else { '_' })
        .collect();
    base = base.trim().replace(' ', "_");
    if base.is_empty() {
        base = "equation".to_string();
    }
    format!("{base}.{extension}")
}

/// A usable document title: the supplied title, or `Equation` when it is
/// missing or is raw LaTeX source rather than a name.
fn document_title(title: &str) -> String {
    let trimmed = title.trim();
    if trimmed.is_empty()
        || trimmed.contains('\\')
        || trimmed.contains('^')
        || trimmed.contains('{')
        || trimmed.contains('}')
    {
        "Equation".to_string()
    } else {
        trimmed.to_string()
    }
}

fn json_body(req: &HttpRequest) -> CliResult<Value> {
    serde_json::from_slice::<Value>(&req.body)
        .map_err(|error| CliError::usage(format!("Invalid JSON body: {error}")))
}

fn api_error(status: u16, message: &str) -> HttpResponse {
    HttpResponse::json(status, &json!({ "ok": false, "error": message }))
}

/// Environment variable naming the desktop shell's instance record. The
/// desktop shell sets it on the service process it starts so the editor can
/// ask the shell to open a focus window.
const DESKTOP_CHANNEL_ENV: &str = "FORMULARLY_DESKTOP_CHANNEL";

fn desktop_channel_path() -> Option<PathBuf> {
    let value = std::env::var(DESKTOP_CHANNEL_ENV).ok()?;
    let trimmed = value.trim();
    if trimmed.is_empty() {
        None
    } else {
        Some(PathBuf::from(trimmed))
    }
}

/// Loopback address and secret of the desktop shell that owns this service.
struct DesktopChannel {
    port: u16,
    secret: String,
}

fn read_desktop_channel(path: &Path) -> Result<DesktopChannel, String> {
    let text = std::fs::read_to_string(path)
        .map_err(|error| format!("The desktop shell is not reachable: {error}"))?;
    let value: Value = serde_json::from_str(&text)
        .map_err(|error| format!("The desktop shell record is not valid JSON: {error}"))?;
    if value.get("service").and_then(Value::as_str) != Some("formularly-desktop") {
        return Err("The desktop shell record belongs to another application".to_string());
    }
    if value.get("protocol").and_then(Value::as_u64) != Some(1) {
        return Err("The desktop shell record uses another protocol version".to_string());
    }
    let port = value
        .get("port")
        .and_then(Value::as_u64)
        .and_then(|port| u16::try_from(port).ok())
        .filter(|port| *port != 0)
        .ok_or_else(|| "The desktop shell record has no port".to_string())?;
    let secret = value
        .get("secret")
        .and_then(Value::as_str)
        .filter(|secret| !secret.is_empty())
        .ok_or_else(|| "The desktop shell record has no secret".to_string())?
        .to_string();
    Ok(DesktopChannel { port, secret })
}

fn send_desktop_focus(
    channel: &DesktopChannel,
    tool: &str,
    window_id: Option<&str>,
    timeout: Duration,
) -> Result<Value, String> {
    let address = std::net::SocketAddr::from(([127, 0, 0, 1], channel.port));
    let mut stream = std::net::TcpStream::connect_timeout(&address, timeout)
        .map_err(|error| format!("Could not reach the desktop shell: {error}"))?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let mut request = json!({ "secret": channel.secret, "action": "focus", "arg": tool });
    if let Some(id) = window_id {
        request["window"] = json!(id);
    }
    let mut line = serde_json::to_string(&request)
        .map_err(|error| format!("Could not encode the focus request: {error}"))?;
    line.push('\n');
    stream
        .write_all(line.as_bytes())
        .map_err(|error| format!("Could not send the focus request: {error}"))?;
    let _ = stream.flush();
    let mut buffer: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        let count = match stream.read(&mut chunk) {
            Ok(count) => count,
            Err(error) if error.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(format!("Could not read the desktop shell reply: {error}")),
        };
        if count == 0 {
            break;
        }
        if let Some(position) = chunk[..count].iter().position(|byte| *byte == b'\n') {
            buffer.extend_from_slice(&chunk[..position]);
            break;
        }
        buffer.extend_from_slice(&chunk[..count]);
        if buffer.len() > 65_536 {
            return Err("The desktop shell reply is too large".to_string());
        }
    }
    if buffer.is_empty() {
        return Err("The desktop shell closed the connection without a reply".to_string());
    }
    serde_json::from_slice::<Value>(&buffer)
        .map_err(|error| format!("The desktop shell sent an invalid reply: {error}"))
}

/// Control request that asks the native window host for another window for
/// the detached tool.
fn native_focus_request(
    url: &str,
    tool: &str,
) -> formularly_window_ipc::ControlRequest {
    let (width, height) = formularly_core::focus::focus_window_size(tool).unwrap_or((900, 700));
    formularly_window_ipc::ControlRequest::open(url, false)
        .with_size(width, height)
        .with_min_size(
            formularly_core::focus::FOCUS_MIN_WIDTH,
            formularly_core::focus::FOCUS_MIN_HEIGHT,
        )
        .with_title(formularly_core::focus::focus_window_title(tool))
}

fn window_host_available(runtime_dir: &Path) -> bool {
    matches!(
        formularly_window_ipc::read_record(&formularly_window_ipc::record_path(runtime_dir)),
        Ok(Some(_))
    )
}

fn desktop_error(status: u16, code: &str, message: &str) -> HttpResponse {
    HttpResponse::json(status, &json!({ "ok": false, "code": code, "error": message }))
}

fn desktop_status_value(ctx: &ServerContext) -> Value {
    let desktop_shell = desktop_channel_path()
        .as_deref()
        .and_then(|path| read_desktop_channel(path).ok())
        .is_some();
    let window_host = window_host_available(&ctx.runtime_dir);
    let mut sizes = serde_json::Map::new();
    for (name, width, height) in formularly_core::focus::FOCUS_WINDOW_SIZES {
        sizes.insert(name.to_string(), json!([width, height]));
    }
    json!({
        "ok": true,
        "desktop": desktop_shell || window_host,
        "desktopShell": desktop_shell,
        "windowHost": window_host,
        "tools": formularly_core::focus::FOCUS_TOOLS,
        "sizes": sizes,
    })
}

fn handle_desktop_focus(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    let body = match json_body(req) {
        Ok(value) => value,
        Err(error) => return desktop_error(400, "invalid_json", &error.message),
    };
    let tool = match body.get("tool").and_then(Value::as_str) {
        Some(tool) if formularly_core::focus::is_focus_tool(tool) => tool,
        Some(tool) => {
            return desktop_error(
                400,
                "invalid_tool",
                &format!(
                    "Unknown tool '{tool}'; expected one of: {}",
                    formularly_core::focus::FOCUS_TOOLS.join(", ")
                ),
            )
        }
        None => return desktop_error(400, "missing_tool", "Missing 'tool'"),
    };
    let window_id = match body.get("window") {
        None | Some(Value::Null) => None,
        Some(Value::String(id)) => match formularly_core::focus::validate_focus_window_id(id) {
            Ok(()) => Some(id.as_str()),
            Err(message) => return desktop_error(400, "invalid_window", &message),
        },
        Some(_) => return desktop_error(400, "invalid_window", "'window' must be a string"),
    };

    // The desktop shell manages the service: relay the request over its
    // loopback channel; the shell asks the window host for the new window.
    if let Some(path) = desktop_channel_path() {
        let channel = match read_desktop_channel(&path) {
            Ok(channel) => channel,
            Err(message) => return desktop_error(503, "desktop_unavailable", &message),
        };
        return match send_desktop_focus(&channel, tool, window_id, Duration::from_secs(3)) {
            Ok(response) if response.get("ok").and_then(Value::as_bool) == Some(true) => {
                HttpResponse::json(200, &response)
            }
            Ok(response) => {
                let message = response
                    .get("error")
                    .and_then(Value::as_str)
                    .unwrap_or("The desktop shell could not open the focus window.");
                desktop_error(502, "focus_failed", message)
            }
            Err(message) => desktop_error(503, "desktop_unavailable", &message),
        };
    }

    // Started from the command line in the native window host: ask the host
    // for another window directly.
    let base = format!("{}://127.0.0.1:{}/", ctx.scheme, ctx.port);
    let focus_url = match formularly_core::focus::focus_url(&base, tool, window_id) {
        Ok(url) => url,
        Err(message) => return desktop_error(400, "invalid_tool", &message),
    };
    match formularly_window_ipc::send_control(
        &ctx.runtime_dir,
        &native_focus_request(&focus_url, tool),
        formularly_window_ipc::REQUEST_TIMEOUT,
    ) {
        Ok(response) => {
            let mut body = json!({ "ok": true, "url": focus_url, "opened": "app" });
            if let Some(window) = response.window_id {
                body["windowId"] = json!(window);
            }
            HttpResponse::json(200, &body)
        }
        Err(formularly_window_ipc::WindowClientError::Failed(message)) => {
            desktop_error(502, "focus_failed", &message)
        }
        Err(formularly_window_ipc::WindowClientError::NotRunning) => desktop_error(
            503,
            "desktop_unavailable",
            "The desktop shell is not managing this window; open the focus window in the browser instead.",
        ),
    }
}

fn handle_equation_update(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    use base64::Engine as _;
    let body = match json_body(req) {
        Ok(value) => value,
        Err(error) => return api_error(400, &error.message),
    };
    let id = body.get("id").and_then(Value::as_str).unwrap_or("");
    if id.trim().is_empty() {
        return api_error(400, "Missing 'id'");
    }
    let input = if let Some(latex) = body.get("latex").and_then(Value::as_str) {
        latex.to_string()
    } else if let Some(ast) = body.get("ast").filter(|value| value.is_object()) {
        ast.to_string()
    } else {
        return api_error(400, "Missing 'latex' or 'ast'");
    };
    let (bytes, file_target) = if let Some(encoded) = body.get("bytes").and_then(Value::as_str) {
        match base64::engine::general_purpose::STANDARD.decode(encoded) {
            Ok(data) => (data, None),
            Err(error) => return api_error(400, &format!("Invalid base64 document: {error}")),
        }
    } else if let Some(file) = body.get("file").and_then(Value::as_str) {
        match std::fs::read(file) {
            Ok(data) => {
                let target = body
                    .get("out")
                    .and_then(Value::as_str)
                    .unwrap_or(file)
                    .to_string();
                (data, Some(target))
            }
            Err(error) => return api_error(400, &format!("Cannot read {file}: {error}")),
        }
    } else {
        return api_error(400, "Missing 'bytes' or 'file'");
    };
    let engine = match ctx.engine() {
        Ok(engine) => engine,
        Err(error) => return api_error(500, &error.message),
    };
    match crate::update::update_document_bytes(&bytes, id, &input, &engine) {
        Ok((updated, mut report)) => {
            if let Some(object) = report.as_object_mut() {
                if let Some(target) = file_target {
                    if let Err(error) = std::fs::write(&target, &updated) {
                        return api_error(500, &format!("Cannot write {target}: {error}"));
                    }
                    object.insert("file".to_string(), json!(target));
                } else {
                    object.insert(
                        "bytes_base64".to_string(),
                        json!(base64::engine::general_purpose::STANDARD.encode(&updated)),
                    );
                }
            }
            HttpResponse::json(200, &report)
        }
        Err(error) => api_error(400, &error.message),
    }
}

/// Copy one equation to the native clipboard as Formularly's own embedded
/// object, with a vector picture and text/LaTeX fallbacks for other programs.
/// The Formularly equation on the clipboard, for Paste inside Formularly.
/// A Formularly copy carries the equation for Word and PowerPoint but no
/// plain text, so the page cannot read it itself. Only the app's own page may
/// read it (same rule as the handoff routes).
fn handle_clipboard_equation(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    if req.method != "GET" {
        return HttpResponse::json(
            405,
            &json!({ "ok": false, "code": "method_not_allowed", "error": "Use GET to read the clipboard equation" }),
        );
    }
    if !ctx.handoff.is_own_page_request(req) {
        return HttpResponse::json(
            403,
            &json!({ "ok": false, "code": "forbidden_origin", "error": "Only the Formularly page may read the clipboard" }),
        );
    }
    #[cfg(windows)]
    let read = formularly_ole::win::clipboard::read_equation_payload();
    #[cfg(not(windows))]
    let read = crate::clipboard_macos::read_equation_payload();
    match read {
        Ok(Some(text)) => match serde_json::from_str::<Value>(&text) {
            Ok(payload) => HttpResponse::json(200, &json!({ "ok": true, "payload": payload })),
            Err(error) => api_error(500, &format!("the clipboard equation data is not valid JSON: {error}")),
        },
        Ok(None) => HttpResponse::json(200, &json!({ "ok": true, "payload": null })),
        Err(error) => api_error(500, &error),
    }
}

/// The plain text on the clipboard, for Paste in Formularly's own macOS
/// window: WebKit does not let the page read text copied by another program.
/// Elsewhere the page reads the text itself and the answer is empty.
fn handle_clipboard_text(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    if req.method != "GET" {
        return HttpResponse::json(
            405,
            &json!({ "ok": false, "code": "method_not_allowed", "error": "Use GET to read the clipboard text" }),
        );
    }
    if !ctx.handoff.is_own_page_request(req) {
        return HttpResponse::json(
            403,
            &json!({ "ok": false, "code": "forbidden_origin", "error": "Only the Formularly page may read the clipboard" }),
        );
    }
    match crate::clipboard_macos::read_plain_text() {
        Ok(text) => HttpResponse::json(200, &json!({ "ok": true, "text": text })),
        Err(error) => api_error(500, &error),
    }
}

fn handle_clipboard_copy(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    if req.method != "POST" {
        return HttpResponse::json(
            405,
            &json!({ "ok": false, "code": "method_not_allowed", "error": "Use POST to copy an equation" }),
        );
    }
    let body = match json_body(req) {
        Ok(value) => value,
        Err(error) => return api_error(400, &error.message),
    };
    let latex = body
        .get("latex")
        .and_then(Value::as_str)
        .map(str::to_string)
        .filter(|value| !value.trim().is_empty());
    let ast = body.get("ast").filter(|value| value.is_object()).cloned();
    if latex.is_none() && ast.is_none() {
        return api_error(400, "provide latex or ast");
    }
    let title = document_title(body.get("title").and_then(Value::as_str).unwrap_or("Equation"));
    let color = body
        .get("color")
        .and_then(Value::as_str)
        .unwrap_or(crate::engine::DEFAULT_COLOR)
        .to_string();
    let inline = body.get("inline").and_then(Value::as_bool).unwrap_or(false);
    let engine = match ctx.engine() {
        Ok(engine) => engine,
        Err(error) => return api_error(500, &error.message),
    };
    let request = EquationRequest {
        latex,
        ast,
        title: title.clone(),
        description: String::new(),
        numbered: false,
        inline,
        source: "clipboard".to_string(),
    };
    let preferences = body
        .get("preferences")
        .filter(|value| value.is_object())
        .cloned()
        .or_else(|| {
            let sizes = body.get("sizes").filter(|value| value.is_object());
            let spacing = body.get("spacing").filter(|value| value.is_object());
            if sizes.is_some() || spacing.is_some() {
                let mut map = serde_json::Map::new();
                if let Some(sizes) = sizes {
                    map.insert("sizes".to_string(), sizes.clone());
                }
                if let Some(spacing) = spacing {
                    map.insert("spacing".to_string(), spacing.clone());
                }
                Some(Value::Object(map))
            } else {
                None
            }
        });
    let built = match build_equation_with_preferences(&engine, &request, 12.0, DEFAULT_DPI, &color, preferences.as_ref()) {
        Ok(built) => built,
        Err(error) => return api_error(400, &error.message),
    };
    let emf = match ole_render_emf(&engine, &built.payload) {
        Ok(emf) => emf,
        Err(error) => return api_error(500, &format!("could not render the equation picture: {error}")),
    };
    #[cfg(windows)]
    {
        let item = formularly_ole::win::clipboard::ClipboardEquation {
            payload_json: &built.payload_json,
            emf: &emf,
            latex: &built.latex,
            title: &title,
            width_pt: built.metrics.width_pt,
            height_pt: built.metrics.height_pt,
        };
        match formularly_ole::win::clipboard::copy_equation(&item) {
            Ok(()) => HttpResponse::json(
                200,
                &json!({
                    "ok": true,
                    "format": "ole-object",
                    "id": built.id,
                    "rev": built.rev,
                    "latex": built.latex,
                    "title": title,
                    "formats": [
                        "Embed Source",
                        "Object Descriptor",
                        "CF_ENHMETAFILE",
                        "CF_METAFILEPICT",
                        "Formularly Equation Data",
                        "LaTeX"
                    ]
                }),
            ),
            Err(error) => api_error(500, &format!("could not copy to the clipboard: {error}")),
        }
    }
    #[cfg(target_os = "macos")]
    {
        let _ = (emf, inline);
        let payload_value: Value = serde_json::from_str(&built.payload_json).unwrap_or(Value::Null);
        let flavours = crate::clipboard_macos::clipboard_flavours(
            &payload_value,
            &built.payload_json,
            &built.png,
            &built.svg,
            &built.latex,
        );
        let formats: Vec<String> = flavours.iter().map(|(name, _)| name.clone()).collect();
        match crate::clipboard_macos::write_pasteboard(&flavours) {
            Ok(()) => HttpResponse::json(
                200,
                &json!({
                    "ok": true,
                    "format": "macos-pasteboard",
                    "id": built.id,
                    "rev": built.rev,
                    "latex": built.latex,
                    "title": title,
                    "formats": formats
                }),
            ),
            Err(error) => api_error(500, &format!("could not copy to the clipboard: {error}")),
        }
    }
    #[cfg(all(not(windows), not(target_os = "macos")))]
    {
        let _ = (emf, inline);
        HttpResponse::json(
            200,
            &json!({
                "ok": false,
                "code": "bare_picture_only",
                "error": "An editable Formularly object can be placed on the clipboard on Windows; this system copies the picture and text through the browser clipboard.",
                "platform": std::env::consts::OS,
                "id": built.id,
                "rev": built.rev,
                "latex": built.latex,
                "title": title
            }),
        )
    }
}

fn handle_export(ctx: &ServerContext, format: &str, req: &HttpRequest) -> HttpResponse {
    let body = match json_body(req) {
        Ok(value) => value,
        Err(error) => return api_error(400, &error.message),
    };
    let engine = match ctx.engine() {
        Ok(engine) => engine,
        Err(error) => return api_error(500, &error.message),
    };
    let raw_title = body.get("title").and_then(Value::as_str);
    let title = document_title(raw_title.unwrap_or("Equation"));
    // An explicit empty title asks for a document without a heading (the Office
    // add-ins insert an equation at the cursor); it still names the download.
    let heading = match raw_title {
        Some(value) if value.trim().is_empty() => String::new(),
        Some(value) => document_title(value),
        None => title.clone(),
    };
    let color = body
        .get("color")
        .and_then(Value::as_str)
        .unwrap_or(crate::engine::DEFAULT_COLOR)
        .to_string();
    let inline_flag = body.get("inline").and_then(Value::as_bool).unwrap_or(false);
    let picture_format = match body
        .get("picture")
        .or_else(|| body.get("picture_format"))
        .and_then(Value::as_str)
    {
        Some(raw) => match crate::owndocs::ExportPictureFormat::parse(raw) {
            Some(format) => format,
            None => return api_error(400, "picture must be emf, wmf or png"),
        },
        None => crate::owndocs::ExportPictureFormat::Emf,
    };
    let id_override = body.get("id").and_then(Value::as_str).map(str::to_string);
    let rev_override = body.get("rev").and_then(Value::as_u64).map(|value| value as u32);
    let preferences = body
        .get("preferences")
        .filter(|value| value.is_object())
        .cloned()
        .or_else(|| {
            let sizes = body.get("sizes").filter(|value| value.is_object());
            let spacing = body.get("spacing").filter(|value| value.is_object());
            if sizes.is_some() || spacing.is_some() {
                let mut map = serde_json::Map::new();
                if let Some(sizes) = sizes {
                    map.insert("sizes".to_string(), sizes.clone());
                }
                if let Some(spacing) = spacing {
                    map.insert("spacing".to_string(), spacing.clone());
                }
                Some(Value::Object(map))
            } else {
                None
            }
        });
    let mut items: Vec<EquationRequest> = Vec::new();
    if let Some(list) = body.get("equations").and_then(Value::as_array) {
        for item in list {
            let latex = item.get("latex").and_then(Value::as_str).map(str::to_string);
            let ast = item.get("ast").filter(|value| value.is_object()).cloned();
            items.push(EquationRequest {
                latex,
                ast,
                title: String::new(),
                description: item.get("description").and_then(Value::as_str).unwrap_or("").to_string(),
                numbered: item.get("numbered").and_then(Value::as_bool).unwrap_or(false),
                inline: item.get("inline").and_then(Value::as_bool).unwrap_or(inline_flag),
                source: "editor".to_string(),
            });
        }
    } else {
        let latex = body.get("latex").and_then(Value::as_str).map(str::to_string);
        let ast = body.get("ast").filter(|value| value.is_object()).cloned();
        items.push(EquationRequest {
            latex,
            ast,
            title: String::new(),
            description: body.get("description").and_then(Value::as_str).unwrap_or("").to_string(),
            numbered: body.get("numbered").and_then(Value::as_bool).unwrap_or(false),
            inline: inline_flag,
            source: "editor".to_string(),
        });
    }
    if items.is_empty() || (items[0].latex.is_none() && items[0].ast.is_none()) {
        return api_error(400, "provide latex or ast");
    }
    match format {
        "svg" | "png" => {
            let item = &items[0];
            let font_size = body.get("font_size").and_then(Value::as_f64).unwrap_or(24.0);
            let dpi = if format == "png" {
                body.get("dpi").and_then(Value::as_u64).unwrap_or(DEFAULT_DPI as u64) as u32
            } else {
                72
            };
            let identity = EquationIdentity {
                id: id_override.clone(),
                rev: rev_override,
                ..EquationIdentity::default()
            };
            let built = match build_equation_with_identity_and_preferences(&engine, item, font_size, dpi, &color, &identity, preferences.as_ref()) {
                Ok(built) => built,
                Err(error) => return api_error(400, &error.message),
            };
            let revision = built.rev.to_string();
            if format == "svg" {
                HttpResponse::new(200, "image/svg+xml", built.svg.into_bytes())
                    .with_header(
                        "Content-Disposition",
                        &format!("attachment; filename=\"{}\"", sanitize_filename(&title, "svg")),
                    )
                    .with_header("X-Equation-Id", &built.id)
                    .with_header("X-Equation-Rev", &revision)
                    .with_header("X-Equation-Picture", "svg")
            } else {
                HttpResponse::new(200, "image/png", built.png)
                    .with_header(
                        "Content-Disposition",
                        &format!("attachment; filename=\"{}\"", sanitize_filename(&title, "png")),
                    )
                    .with_header("X-Equation-Id", &built.id)
                    .with_header("X-Equation-Rev", &revision)
                    .with_header("X-Equation-Picture", "png")
            }
        }
        "docx" | "pptx" => {
            let numbered = body.get("numbered").and_then(Value::as_bool).unwrap_or(false);
            let font_pt = body.get("fontsize").and_then(Value::as_f64).unwrap_or(DEFAULT_FONT_PT);
            let mut prepared = Vec::new();
            for (index, item) in items.iter().enumerate() {
                let identity = if index == 0 {
                    EquationIdentity {
                        id: id_override.clone(),
                        rev: rev_override,
                        ..EquationIdentity::default()
                    }
                } else {
                    EquationIdentity::default()
                };
                let built = match build_equation_with_identity_and_preferences(
                    &engine,
                    item,
                    font_pt,
                    DEFAULT_DPI,
                    &color,
                    &identity,
                    preferences.as_ref(),
                ) {
                    Ok(built) => built,
                    Err(error) => return api_error(400, &error.message),
                };
                prepared.push(ExportEquation { built, word_xml: None });
            }
            let description = body.get("description").and_then(Value::as_str).unwrap_or("");
            let built_list: Vec<crate::payload::BuiltEquation> = prepared.iter().map(|item| item.built.clone()).collect();
            let bytes = if format == "docx" {
                crate::owndocs::build_docx_with_format(&engine, &heading, description, &built_list, numbered, font_pt, DEFAULT_DPI, &color, picture_format)
            } else {
                crate::owndocs::build_pptx_with_format(&engine, &heading, description, &built_list, numbered, font_pt, DEFAULT_DPI, &color, picture_format)
            };
            let bytes = match bytes {
                Ok(bytes) => bytes,
                Err(error) => return api_error(500, &error.message),
            };
            let validation = validate_package(&bytes, format).unwrap_or_else(|_| json!({ "ok": false }));
            let mime = if format == "docx" {
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            } else {
                "application/vnd.openxmlformats-officedocument.presentationml.presentation"
            };
            let first_id = validation["own_equations"][0]["id"].as_str().unwrap_or("").to_string();
            let first_rev = validation["own_equations"][0]["rev"].as_u64().unwrap_or(1);
            let mut response = HttpResponse::new(200, mime, bytes)
                .with_header(
                    "Content-Disposition",
                    &format!("attachment; filename=\"{}\"", sanitize_filename(&title, format)),
                )
                .with_header("X-Equation-Validation", &canonical_json(&validation))
                .with_header("X-Equation-Picture", picture_format.as_str());
            if !first_id.is_empty() {
                response = response
                    .with_header("X-Equation-Id", &first_id)
                    .with_header("X-Equation-Rev", &first_rev.to_string());
            }
            response
        }
        other => api_error(404, &format!("unsupported export format: {other}")),
    }
}

fn bearer_ok(req: &HttpRequest, token: &str) -> bool {
    let Some(header) = req.header("authorization") else { return false };
    let Some(value) = header.strip_prefix("Bearer ") else { return false };
    value == token
}

/// How long an editing session stays registered with the service.
const OLE_SESSION_MAX_AGE: f64 = 24.0 * 60.0 * 60.0;
/// Largest preview picture accepted from the editor.
const OLE_PREVIEW_MAX_BYTES: usize = 8 * 1024 * 1024;

fn ole_error(status: u16, code: &str, message: &str) -> HttpResponse {
    HttpResponse::json(status, &json!({ "ok": false, "code": code, "error": message }))
}

fn ole_manifest_response(value: &Value) -> HttpResponse {
    HttpResponse::text(
        200,
        &crate::office_automation::manifest_encode(crate::office_automation::PROTOCOL, value),
    )
}

fn ole_session_id_ok(text: &str) -> bool {
    text.len() == 32 && text.chars().all(|ch| ch.is_ascii_hexdigit())
}

fn ole_client_id_ok(text: &str) -> bool {
    !text.is_empty()
        && text.len() <= 64
        && text
            .chars()
            .all(|ch| ch.is_ascii_alphanumeric() || ch == '-' || ch == '_')
}

fn ole_safe_file_name(name: &str) -> bool {
    let trimmed = name.trim();
    !trimmed.is_empty()
        && trimmed != "."
        && trimmed != ".."
        && !trimmed.contains('/')
        && !trimmed.contains('\\')
        && !trimmed.contains('\0')
}

fn ole_preview_content_type(kind: &str) -> &'static str {
    match kind {
        "png" => "image/png",
        "emf" => "image/x-emf",
        "wmf" => "image/x-wmf",
        "svg" => "image/svg+xml",
        "jpeg" | "jpg" => "image/jpeg",
        "gif" => "image/gif",
        "bmp" => "image/bmp",
        _ => "application/octet-stream",
    }
}

fn ole_decode_preview(body: &Value) -> Result<Option<Vec<u8>>, String> {
    use base64::Engine as _;
    let encoded = body
        .get("preview")
        .and_then(|preview| preview.get("base64"))
        .and_then(Value::as_str)
        .or_else(|| body.get("previewBase64").and_then(Value::as_str));
    let Some(encoded) = encoded else {
        return Ok(None);
    };
    let bytes = base64::engine::general_purpose::STANDARD
        .decode(encoded.as_bytes())
        .map_err(|error| format!("preview picture is not valid base64: {error}"))?;
    if bytes.is_empty() {
        return Err("preview picture is empty".to_string());
    }
    if bytes.len() > OLE_PREVIEW_MAX_BYTES {
        return Err("preview picture is too large".to_string());
    }
    match formularly_ole::protocol::PreviewKind::sniff(&bytes) {
        formularly_ole::protocol::PreviewKind::Unknown => {
            Err("preview is not a picture (PNG, EMF, WMF, SVG, JPEG, GIF or BMP)".to_string())
        }
        _ => Ok(Some(bytes)),
    }
}

fn ole_find<'a>(state: &'a OleState, session_id: &str) -> Option<&'a OleSessionRecord> {
    state.sessions.iter().find(|item| item.id == session_id)
}

/// Editing sessions for equation objects: register a prepared session, list
/// the ones waiting for a window, fetch the request, and store the result
/// document the OLE server waits for.
/// Presentation settings recorded in an equation payload.
fn ole_presentation(payload: &Value) -> (f64, String, u32) {
    let style = payload.get("style").cloned().unwrap_or(Value::Null);
    let render = payload.get("render").cloned().unwrap_or(Value::Null);
    let size = style
        .get("fontSize")
        .or_else(|| style.get("size_pt"))
        .or_else(|| render.get("font_size_pt"))
        .and_then(Value::as_f64)
        .filter(|value| *value > 0.0 && *value <= 144.0)
        .unwrap_or(12.0);
    let color = style
        .get("color")
        .or_else(|| render.get("color"))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .unwrap_or(crate::engine::DEFAULT_COLOR)
        .to_string();
    let dpi = render
        .get("dpi")
        .and_then(Value::as_u64)
        .filter(|value| *value > 0)
        .unwrap_or(DEFAULT_DPI as u64) as u32;
    (size, color, dpi)
}

/// The vector pictures rendered for an edited equation payload.
struct OlePictures {
    /// Enhanced metafile: the main presentation stored in the object's
    /// preview stream.
    emf: Vec<u8>,
    /// Placeable Windows metafile: the classic `CF_METAFILEPICT`
    /// presentation Word and PowerPoint cache for an embedded object.
    wmf: Option<Vec<u8>>,
    /// Size of the drawn picture in points (width, height, depth below the
    /// baseline).
    size_pt: (f64, f64, f64),
}

/// Render the pictures for an edited payload and make the payload's `render`
/// record describe exactly those pictures.
///
/// The editor sends the size it measured itself, but the container sizes the
/// object from the `render` record and draws the metafile into that box, so a
/// record that differs from the picture squashes or stretches the equation.
/// The record is rebuilt from the drawn picture (keeping font size,
/// resolution, colour and any other fields), the hashes are recomputed, and the
/// pictures are drawn once more so the payload they carry is the final one.
fn ole_render_pictures_sized(engine: &Engine, payload: &mut Value) -> Result<OlePictures, String> {
    let first = ole_render_pictures(engine, payload)?;
    let (width_pt, height_pt, depth_pt) = first.size_pt;
    if !(width_pt > 0.0 && height_pt > 0.0) {
        return Ok(first);
    }
    let current = payload.get("render").cloned().unwrap_or(Value::Null);
    let same = |key: &str, value: f64| {
        current
            .get(key)
            .and_then(Value::as_f64)
            .map(|stored| (stored - value).abs() <= 0.01)
            .unwrap_or(false)
    };
    if same("width_pt", width_pt) && same("height_pt", height_pt) && same("depth_pt", depth_pt) {
        return Ok(first);
    }
    let (size, color, dpi) = ole_presentation(payload);
    let derived = formularly_core::model::derive_render(
        width_pt,
        height_pt,
        depth_pt,
        &formularly_core::model::RenderOptions {
            font_size_pt: size,
            dpi: dpi as i64,
            color: &color,
            media: current.get("media").cloned(),
        },
    );
    let mut render = current.as_object().cloned().unwrap_or_default();
    if let Value::Object(fields) = derived {
        for (key, value) in fields {
            render.insert(key, value);
        }
    }
    if let Some(map) = payload.as_object_mut() {
        map.insert("render".to_string(), Value::Object(render));
    }
    formularly_core::payload::reseal_hashes(payload);
    ole_render_pictures(engine, payload)
}

/// Render the vector EMF and WMF pictures for an edited equation payload.
///
/// Containers draw the embedded object from a metafile, so the picture
/// returned with an edit is always the vector picture produced by the picture
/// writer, never a bitmap snapshot. Both metafile forms come from the same
/// layout pass.
fn ole_render_pictures(engine: &Engine, payload: &Value) -> Result<OlePictures, String> {
    let ast = payload
        .get("ast")
        .filter(|value| value.is_object())
        .ok_or_else(|| "the equation payload has no ast".to_string())?;
    let (size, color, dpi) = ole_presentation(payload);
    let canonical = serde_json::to_string(payload).map_err(|error| error.to_string())?;
    let prefs = payload
        .pointer("/extra/preferences")
        .and_then(Value::as_object)
        .or_else(|| payload.get("preferences").and_then(Value::as_object));
    let sizes = prefs
        .and_then(|prefs| prefs.get("sizes"))
        .filter(|value| value.is_object())
        .cloned();
    let spacing = prefs
        .and_then(|prefs| prefs.get("spacing"))
        .filter(|value| value.is_object())
        .cloned();
    let options = formularly_picture::PictureOptions {
        font_size_pt: size,
        dpi: dpi as f64,
        color,
        payload: Some(canonical),
        sizes,
        spacing,
    };
    let picture = formularly_picture::render_picture(engine.inner(), ast, &options)
        .map_err(|error| error.to_string())?;
    if picture.emf.is_empty() {
        return Err("the rendered picture is empty".to_string());
    }
    let size_pt = (picture.width_pt, picture.height_pt, picture.depth_pt);
    let wmf = if picture.wmf.is_empty() { None } else { Some(picture.wmf) };
    Ok(OlePictures { emf: picture.emf, wmf, size_pt })
}

/// Render the vector EMF picture for an edited equation payload.
fn ole_render_emf(engine: &Engine, payload: &Value) -> Result<Vec<u8>, String> {
    ole_render_pictures(engine, payload).map(|pictures| pictures.emf)
}

/// Create an editing session for an equation supplied by an Office add-in.
///
/// The add-in cannot create a private directory or hand an embedded object's
/// storage to the OLE server on macOS or in Word/PowerPoint for the web, so
/// the local service builds the canonical payload from the LaTeX/AST or
/// accepts a complete payload, writes the same `request.json`/`equation.eqe`
/// session files the OLE server uses, and returns the editor address
/// (`?olesession=<id>`). The editor posts its result through the normal OLE
/// session result endpoint; the add-in reads it back from `/result`.
fn handle_ole_inline_session(
    ctx: &ServerContext,
    body: &Value,
    session_id: &str,
    now: f64,
    wants_manifest: bool,
) -> HttpResponse {
    let mode = body
        .get("mode")
        .and_then(Value::as_str)
        .unwrap_or("panel")
        .to_ascii_lowercase();
    let mode = if mode == "window" { "window".to_string() } else if mode == "panel" || mode == "auto" { "panel".to_string() } else {
        return ole_error(400, "invalid_mode", "Field 'mode' must be 'panel' or 'window'");
    };
    let host = body
        .get("host")
        .and_then(Value::as_str)
        .unwrap_or("office")
        .to_ascii_lowercase();
    let host = match host.as_str() {
        "word" => "word",
        "powerpoint" => "powerpoint",
        _ => "office",
    };
    let source = body
        .get("source")
        .and_then(Value::as_str)
        .unwrap_or(match host {
            "word" => "word",
            "powerpoint" => "powerpoint",
            _ => "editor",
        })
        .to_string();
    let inline = body.get("inline").and_then(Value::as_bool).unwrap_or_else(|| {
        body.get("kind").and_then(Value::as_str) == Some("inline")
            || body.get("display").and_then(Value::as_bool) == Some(false)
    });
    let mut payload = if let Some(existing) = body.get("payload").filter(|value| value.is_object()) {
        existing.clone()
    } else if let Some(existing) = body.get("equation").filter(|value| value.is_object()) {
        existing.clone()
    } else {
        let engine = match ctx.engine() {
            Ok(engine) => engine,
            Err(error) => return ole_error(500, "engine_unavailable", &error.message),
        };
        let latex = body.get("latex").and_then(Value::as_str).map(str::to_string);
        let ast = body.get("ast").filter(|value| value.is_object()).cloned();
        let has_latex = latex.as_deref().map(|text| !text.trim().is_empty()).unwrap_or(false);
        if !has_latex && ast.is_none() {
            return ole_error(
                400,
                "missing_equation",
                "Provide 'latex', 'ast' or a complete 'payload' for the equation",
            );
        }
        let title = body.get("title").and_then(Value::as_str).unwrap_or("").to_string();
        let request = EquationRequest {
            latex,
            ast,
            title,
            description: String::new(),
            numbered: false,
            inline,
            source: source.clone(),
        };
        let id_override = body
            .get("equationId")
            .or_else(|| body.get("id"))
            .and_then(Value::as_str)
            .map(str::to_string);
        let rev_override = body.get("rev").and_then(Value::as_u64).map(|value| value as u32);
        let identity = EquationIdentity {
            id: id_override,
            rev: rev_override,
            source: Some(source.clone()),
            ..EquationIdentity::default()
        };
        let font_pt = body
            .get("fontsize")
            .or_else(|| body.get("font_size"))
            .and_then(Value::as_f64)
            .unwrap_or(DEFAULT_FONT_PT);
        let color = body
            .get("color")
            .and_then(Value::as_str)
            .unwrap_or(crate::engine::DEFAULT_COLOR);
        match build_equation_with_identity(&engine, &request, font_pt, DEFAULT_DPI, color, &identity) {
            Ok(built) => built.payload.clone(),
            Err(error) => return ole_error(400, "invalid_equation", &error.message),
        }
    };
    let problems = formularly_ole::oleobject::validate_payload(&payload);
    if !problems.is_empty() {
        return HttpResponse::json(
            422,
            &json!({
                "ok": false,
                "code": "invalid_equation",
                "error": problems.join("; "),
                "details": problems,
            }),
        );
    }
    if payload.get("rev").and_then(Value::as_u64).is_none() {
        if let Some(object) = payload.as_object_mut() {
            object.insert("rev".to_string(), json!(1));
        }
    }
    let equation_id = payload
        .get("id")
        .and_then(Value::as_str)
        .or_else(|| body.get("equationId").and_then(Value::as_str))
        .unwrap_or("")
        .to_string();
    let rev = payload.get("rev").and_then(Value::as_u64).unwrap_or(1);
    let kind = payload
        .get("kind")
        .and_then(Value::as_str)
        .unwrap_or(if inline { "inline" } else { "display" })
        .to_string();
    let title = payload
        .get("metadata")
        .and_then(|metadata| metadata.get("title"))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .or_else(|| body.get("title").and_then(Value::as_str).filter(|value| !value.trim().is_empty()))
        .unwrap_or("Equation")
        .to_string();
    let payload_json = canonical_json(&payload);
    let preview = match ole_decode_preview(body) {
        Ok(preview) => preview,
        Err(message) => return ole_error(422, "invalid_preview", &message),
    };
    let preview_kind = preview
        .as_ref()
        .map(|bytes| formularly_ole::protocol::PreviewKind::sniff(bytes))
        .unwrap_or(formularly_ole::protocol::PreviewKind::Unknown);
    let render = payload.get("render").cloned().unwrap_or(Value::Null);
    let width_pt = render.get("width_pt").and_then(Value::as_f64);
    let height_pt = render.get("height_pt").and_then(Value::as_f64);
    let depth_pt = render.get("depth_pt").and_then(Value::as_f64);
    let container_app = body
        .get("containerApplication")
        .and_then(Value::as_str)
        .map(str::to_string)
        .or_else(|| match host {
            "word" => Some("Microsoft Word".to_string()),
            "powerpoint" => Some("Microsoft PowerPoint".to_string()),
            _ => None,
        });
    let edit_request = formularly_ole::session::EditRequest {
        equation_id: equation_id.clone(),
        rev,
        kind: kind.clone(),
        payload_json,
        preview: preview.clone(),
        preview_kind,
        mode: formularly_ole::protocol::OpenMode::parse(&mode)
            .unwrap_or(formularly_ole::protocol::OpenMode::Panel),
        width_pt,
        height_pt,
        baseline_pt: depth_pt,
        container_app,
        container_obj: None,
    };
    {
        let state = match ctx.ole.lock() {
            Ok(state) => state,
            Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
        };
        if state.sessions.iter().any(|item| item.id == session_id)
            || state.completed.iter().any(|item| item.id == session_id)
        {
            return ole_error(409, "session_exists", "The editing session already exists");
        }
    }
    let dir = ctx.edit_root.join(session_id);
    if dir.exists() {
        return ole_error(409, "session_exists", "The editing session already exists");
    }
    if let Err(error) = std::fs::create_dir_all(&dir) {
        return ole_error(500, "session_not_created", &format!("cannot create the session folder: {error}"));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700));
    }
    if let Err(error) = formularly_ole::session::prepare_session(&dir, &edit_request) {
        let _ = std::fs::remove_dir_all(&dir);
        return ole_error(500, "session_not_created", &format!("cannot write the session files: {error}"));
    }
    let (preview_bytes, preview_sha256) = match &preview {
        Some(bytes) => (bytes.len() as u64, Some(sha256_hex(bytes))),
        None => (0, None),
    };
    let record = OleSessionRecord {
        id: session_id.to_string(),
        dir,
        mode: mode.clone(),
        title: title.clone(),
        equation_id: equation_id.clone(),
        rev,
        preview_kind: preview_kind.as_str().to_string(),
        created_at: now,
        claimed_by: None,
        owned: true,
    };
    match ctx.ole.lock() {
        Ok(mut ole) => {
            ole.sessions
                .retain(|item| item.id != session_id && now - item.created_at < OLE_SESSION_MAX_AGE);
            ole.completed
                .retain(|item| item.id != session_id && now - item.created_at < OLE_SESSION_MAX_AGE);
            ole.sessions.push(record);
        }
        Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
    }
    let window_url = format!("{}://127.0.0.1:{}/?olesession={}", ctx.scheme, ctx.port, session_id);
    let response = json!({
        "ok": true,
        "session_id": session_id,
        "mode": mode,
        "title": title,
        "equation_id": equation_id,
        "rev": rev,
        "window_url": window_url,
        "pending_url": "/api/ole/pending",
        "result_url": format!("/api/ole/sessions/{session_id}/result"),
        "preview_kind": preview_kind.as_str(),
        "preview_bytes": preview_bytes,
        "preview_sha256": preview_sha256,
    });
    if wants_manifest {
        return ole_manifest_response(&response);
    }
    HttpResponse::json(200, &response)
}

/// Local automation API used by the Office macros on macOS.
fn handle_automation(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    let name = req
        .path
        .trim_start_matches("/api/automation/")
        .trim_matches('/')
        .to_string();
    let mut wants_json = req.query.split('&').any(|part| part == "format=json");
    if name == "health" && (req.method == "GET" || req.method == "HEAD") {
        let fields = crate::office_automation::health_fields();
        return automation_respond(wants_json, &fields);
    }
    if req.method != "POST" {
        let fields = crate::office_automation::error_fields(&name, "Use POST for this action");
        return automation_respond(wants_json, &fields);
    }
    let body = match json_body(req) {
        Ok(Value::Object(map)) => Value::Object(map),
        Ok(_) => {
            let fields = crate::office_automation::error_fields(&name, "The request body must be a JSON object");
            return automation_respond(wants_json, &fields);
        }
        Err(error) => {
            let fields = crate::office_automation::error_fields(&name, &error.message);
            return automation_respond(wants_json, &fields);
        }
    };
    if body.get("response_format").and_then(Value::as_str) == Some("json") {
        wants_json = true;
    }
    let action = body
        .get("action")
        .and_then(Value::as_str)
        .unwrap_or(&name)
        .to_string();
    let result = match name.as_str() {
        "health" => Ok(crate::office_automation::health_fields()),
        "prepare" => ctx
            .engine()
            .map_err(|error| error.message)
            .and_then(|engine| crate::office_automation::prepare(&engine, &ctx.edit_root, &body)),
        "resolve-selection" | "resolve" => {
            crate::office_automation::resolve_selection(&ctx.edit_root, &body)
        }
        "stage" => crate::office_automation::stage(&ctx.edit_root, &body),
        "take" => crate::office_automation::take(&ctx.edit_root, &body),
        other => Err(format!("unknown endpoint: {other:?}")),
    };
    match result {
        Ok(fields) => automation_respond(wants_json, &fields),
        Err(error) => {
            let fields = crate::office_automation::error_fields(&action, &error);
            automation_respond(wants_json, &fields)
        }
    }
}

fn automation_respond(wants_json: bool, fields: &Value) -> HttpResponse {
    if wants_json {
        HttpResponse::json(200, fields)
    } else {
        HttpResponse::text(
            200,
            &crate::office_automation::manifest_encode(crate::office_automation::PROTOCOL, fields),
        )
    }
}

fn handle_ole(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    let path = req.path.as_str();
    let now = now_epoch();
    if path == "/api/ole/sessions" && req.method == "POST" {
        if !bearer_ok(req, &ctx.token) {
            return HttpResponse::json(
                401,
                &json!({ "ok": false, "code": "authentication_failed", "error": "Missing or invalid bearer token" }),
            )
            .with_header("WWW-Authenticate", "Bearer realm=\"Formularly\"");
        }
        let content_type = req.header("content-type").unwrap_or("");
        if !content_type.to_ascii_lowercase().starts_with("application/json") {
            return ole_error(415, "unsupported_media_type", "Content-Type must be application/json");
        }
        let body = match json_body(req) {
            Ok(value) => value,
            Err(error) => return ole_error(400, "invalid_json", &error.message),
        };
        let wants_manifest = req.query.split('&').any(|part| part == "format=manifest")
            || body.get("response_format").and_then(Value::as_str) == Some("manifest");
        let has_directory = body.get("directory").and_then(Value::as_str).is_some();
        let session_id = match body.get("session_id").and_then(Value::as_str) {
            Some(value) => {
                if !ole_session_id_ok(value) {
                    return ole_error(400, "invalid_session_id", "Field 'session_id' must be 32 hexadecimal characters");
                }
                value.to_string()
            }
            None if !has_directory => random_hex(16),
            None => return ole_error(400, "missing_session_id", "Missing 'session_id'"),
        };
        if !has_directory {
            return handle_ole_inline_session(ctx, &body, &session_id, now, wants_manifest);
        }
        let directory = body.get("directory").and_then(Value::as_str).unwrap_or("");
        let dir = match std::fs::canonicalize(directory) {
            Ok(path) => path,
            Err(error) => return ole_error(400, "session_not_found", &format!("session directory not found: {error}")),
        };
        if !dir.is_dir() {
            return ole_error(400, "session_not_a_directory", "The session path is not a directory");
        }
        let request_text = match std::fs::read_to_string(dir.join(formularly_ole::session::REQUEST_FILE)) {
            Ok(text) => text,
            Err(error) => {
                return ole_error(
                    400,
                    "missing_request",
                    &format!("the session has no request.json: {error}"),
                )
            }
        };
        let request: Value = match serde_json::from_str(&request_text) {
            Ok(value) => value,
            Err(error) => return ole_error(400, "invalid_request", &format!("request.json is not valid JSON: {error}")),
        };
        if request.get("format").and_then(Value::as_str) != Some(formularly_ole::protocol::SESSION_FORMAT) {
            return ole_error(400, "invalid_request", "request.json is not a Formularly editing request");
        }
        if request.get("version").and_then(Value::as_u64) != Some(u64::from(formularly_ole::protocol::SESSION_VERSION)) {
            return ole_error(
                400,
                "unsupported_request_version",
                &format!(
                    "unsupported request version (expected {})",
                    formularly_ole::protocol::SESSION_VERSION
                ),
            );
        }
        let Some(edit_request) = formularly_ole::session::EditRequest::from_json(&request) else {
            return ole_error(400, "invalid_request", "request.json has no equation payload");
        };
        let equation_name = request
            .get("equationFile")
            .and_then(Value::as_str)
            .unwrap_or(formularly_ole::session::EQUATION_FILE);
        if !ole_safe_file_name(equation_name) {
            return ole_error(400, "invalid_request", "request.json names an invalid equation file");
        }
        if !dir.join(equation_name).is_file() {
            return ole_error(400, "missing_equation", "the session has no equation document");
        }
        let mode = body
            .get("mode")
            .and_then(Value::as_str)
            .unwrap_or_else(|| edit_request.mode.as_str())
            .to_ascii_lowercase();
        if mode != "panel" && mode != "window" {
            return ole_error(400, "invalid_mode", "Field 'mode' must be 'panel' or 'window'");
        }
        let payload: Value = serde_json::from_str(&edit_request.payload_json).unwrap_or(Value::Null);
        let title = payload
            .get("metadata")
            .and_then(|metadata| metadata.get("title"))
            .and_then(Value::as_str)
            .filter(|value| !value.trim().is_empty())
            .or_else(|| payload.get("latex").and_then(Value::as_str).filter(|value| !value.trim().is_empty()))
            .unwrap_or("Equation")
            .to_string();
        let preview_path = dir.join(formularly_ole::session::PREVIEW_FILE);
        let (preview_kind, preview_bytes, preview_sha256) = match std::fs::read(&preview_path) {
            Ok(bytes) => (
                formularly_ole::protocol::PreviewKind::sniff(&bytes).as_str().to_string(),
                bytes.len() as u64,
                Some(sha256_hex(&bytes)),
            ),
            Err(_) => (edit_request.preview_kind.as_str().to_string(), 0, None),
        };
        let record = OleSessionRecord {
            id: session_id.to_string(),
            dir,
            mode: mode.clone(),
            title: title.clone(),
            equation_id: edit_request.equation_id.clone(),
            rev: edit_request.rev,
            preview_kind: preview_kind.clone(),
            created_at: now,
            claimed_by: None,
            owned: false,
        };
        let window_url = format!("{}://127.0.0.1:{}/?olesession={session_id}", ctx.scheme, ctx.port);
        match ctx.ole.lock() {
            Ok(mut ole) => {
                ole.sessions
                    .retain(|item| item.id != session_id && now - item.created_at < OLE_SESSION_MAX_AGE);
                ole.sessions.push(record);
            }
            Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
        }
        let response = json!({
            "ok": true, "session_id": session_id, "mode": mode, "title": title,
            "window_url": window_url, "pending_url": "/api/ole/pending",
            "preview_kind": preview_kind, "preview_bytes": preview_bytes,
            "preview_sha256": preview_sha256,
        });
        if wants_manifest {
            return ole_manifest_response(&response);
        }
        return HttpResponse::json(200, &response);
    }
    if path == "/api/ole/pending" && req.method == "GET" {
        let mut ole = match ctx.ole.lock() {
            Ok(value) => value,
            Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
        };
        ole.sessions.retain(|item| now - item.created_at < OLE_SESSION_MAX_AGE);
        let sessions: Vec<Value> = ole
            .sessions
            .iter()
            .filter(|item| item.claimed_by.is_none())
            .map(|item| {
                json!({
                    "session_id": item.id, "mode": item.mode, "title": item.title,
                    "equation_id": item.equation_id, "rev": item.rev,
                    "preview_kind": item.preview_kind, "created_at": item.created_at,
                })
            })
            .collect();
        return HttpResponse::json(200, &json!({ "ok": true, "sessions": sessions }));
    }
    if let Some(rest) = path.strip_prefix("/api/ole/sessions/") {
        let (session_id, action) = match rest.split_once('/') {
            Some((id, tail)) => (id, tail),
            None => (rest, ""),
        };
        if !ole_session_id_ok(session_id) {
            return ole_error(400, "invalid_session_id", "Field 'session_id' must be 32 hexadecimal characters");
        }
        if action == "claim" && req.method == "POST" {
            let body = if req.body.is_empty() { json!({}) } else { match json_body(req) {
                Ok(value) => value,
                Err(error) => return ole_error(400, "invalid_json", &error.message),
            } };
            let client_id = body
                .get("client_id")
                .and_then(Value::as_str)
                .unwrap_or("window")
                .to_string();
            if !ole_client_id_ok(&client_id) {
                return ole_error(400, "invalid_client_id", "Field 'client_id' must be 1 to 64 letters, digits, dashes or underscores");
            }
            let mut ole = match ctx.ole.lock() {
                Ok(value) => value,
                Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
            };
            ole.sessions.retain(|item| now - item.created_at < OLE_SESSION_MAX_AGE);
            let Some(record) = ole.sessions.iter_mut().find(|item| item.id == session_id) else {
                return ole_error(404, "unknown_session", "The editing session is unknown or has expired");
            };
            if let Some(owner) = &record.claimed_by {
                if owner != &client_id {
                    return ole_error(409, "already_claimed", "The equation is already open in another window");
                }
            }
            record.claimed_by = Some(client_id);
            return HttpResponse::json(
                200,
                &json!({
                    "ok": true, "session_id": record.id, "mode": record.mode,
                    "title": record.title, "claimed": true,
                }),
            );
        }
        // DELETE on the session itself withdraws it (handled further down).
        if (action.is_empty() && req.method != "DELETE") || action == "preview" {
            let (dir, mode, title, preview_kind) = match ctx.ole.lock() {
                Ok(ole) => match ole_find(&ole, session_id) {
                    Some(record) => (record.dir.clone(), record.mode.clone(), record.title.clone(), record.preview_kind.clone()),
                    None => return ole_error(404, "unknown_session", "The editing session is unknown or has expired"),
                },
                Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
            };
            if action == "preview" {
                if req.method != "GET" && req.method != "HEAD" {
                    return ole_error(405, "method_not_allowed", "Method not allowed");
                }
                let bytes = match std::fs::read(dir.join(formularly_ole::session::PREVIEW_FILE)) {
                    Ok(bytes) if !bytes.is_empty() => bytes,
                    _ => return ole_error(404, "no_preview", "The editing session has no preview picture"),
                };
                let kind = formularly_ole::protocol::PreviewKind::sniff(&bytes).as_str().to_string();
                return HttpResponse::new(200, ole_preview_content_type(&kind), bytes);
            }
            if req.method != "GET" {
                return ole_error(405, "method_not_allowed", "Method not allowed");
            }
            let request: Value = std::fs::read(dir.join(formularly_ole::session::REQUEST_FILE))
                .ok()
                .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
                .unwrap_or(Value::Null);
            let equation_name = request
                .get("equationFile")
                .and_then(Value::as_str)
                .filter(|name| ole_safe_file_name(name))
                .unwrap_or(formularly_ole::session::EQUATION_FILE);
            let equation: Value = std::fs::read(dir.join(equation_name))
                .ok()
                .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
                .unwrap_or(Value::Null);
            let preview = match std::fs::read(dir.join(formularly_ole::session::PREVIEW_FILE)) {
                Ok(bytes) if !bytes.is_empty() => json!({
                    "kind": formularly_ole::protocol::PreviewKind::sniff(&bytes).as_str(),
                    "bytes": bytes.len(),
                    "sha256": sha256_hex(&bytes),
                    "url": format!("/api/ole/sessions/{session_id}/preview"),
                }),
                _ => json!({ "kind": preview_kind, "bytes": 0, "url": format!("/api/ole/sessions/{session_id}/preview") }),
            };
            return HttpResponse::json(
                200,
                &json!({
                    "ok": true, "session_id": session_id, "mode": mode, "title": title,
                    "request": request, "equation": equation, "preview": preview,
                }),
            );
        }
        if action == "result" && (req.method == "GET" || req.method == "HEAD") {
            let wants_manifest = req.query.split('&').any(|part| part == "format=manifest");
            let dir = match ctx.ole.lock() {
                Ok(ole) => match ole_find(&ole, session_id) {
                    Some(record) => Some(record.dir.clone()),
                    None => ole
                        .completed
                        .iter()
                        .find(|item| item.id == session_id)
                        .map(|item| item.dir.clone()),
                },
                Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
            };
            let Some(dir) = dir else {
                if wants_manifest {
                    return ole_manifest_response(&json!({
                        "ok": false,
                        "error": "The editing session is unknown or has expired",
                    }));
                }
                return ole_error(404, "unknown_session", "The editing session is unknown or has expired");
            };
            let text = match std::fs::read_to_string(dir.join(formularly_ole::session::RESULT_FILE)) {
                Ok(text) => text,
                Err(_) => {
                    if wants_manifest {
                        return ole_manifest_response(&json!({
                            "ok": true, "session_id": session_id, "ready": false, "status": "pending",
                        }));
                    }
                    return HttpResponse::json(
                        200,
                        &json!({ "ok": true, "session_id": session_id, "ready": false, "status": "pending" }),
                    )
                }
            };
            let value: Value = match serde_json::from_str(&text) {
                Ok(value) => value,
                Err(error) => {
                    if wants_manifest {
                        return ole_manifest_response(&json!({
                            "ok": false,
                            "error": format!("the session result is not valid JSON: {error}"),
                        }));
                    }
                    return ole_error(
                        500,
                        "invalid_result",
                        &format!("the session result is not valid JSON: {error}"),
                    )
                }
            };
            let status = value
                .get("status")
                .and_then(Value::as_str)
                .unwrap_or("unknown")
                .to_string();
            let mut out = serde_json::Map::new();
            out.insert("ok".to_string(), json!(true));
            out.insert("ready".to_string(), json!(true));
            out.insert("session_id".to_string(), json!(session_id));
            out.insert("status".to_string(), json!(status));
            if let Some(error) = value.get("error").and_then(Value::as_str) {
                out.insert("error".to_string(), json!(error));
            }
            if matches!(status.as_str(), "saved" | "updated" | "ok") {
                if let Some(equation) = value.get("equation") {
                    if let Some(id) = equation.get("id").and_then(Value::as_str) {
                        out.insert("id".to_string(), json!(id));
                    }
                    if let Some(rev) = equation.get("rev").and_then(Value::as_u64) {
                        out.insert("rev".to_string(), json!(rev));
                    }
                    let canonical = crate::payload::canonical_json(equation);
                    let payload_file = dir.join("result-payload.json");
                    if std::fs::write(&payload_file, canonical.as_bytes()).is_ok() {
                        out.insert(
                            "payload_json".to_string(),
                            json!(payload_file.to_string_lossy().to_string()),
                        );
                    }
                    out.insert("equation".to_string(), equation.clone());
                }
                let preview_file = value
                    .get("previewFile")
                    .and_then(Value::as_str)
                    .filter(|name| ole_safe_file_name(name))
                    .unwrap_or(formularly_ole::session::RESULT_PREVIEW_FILE);
                if let Ok(bytes) = std::fs::read(dir.join(preview_file)) {
                    if !bytes.is_empty() {
                        use base64::Engine as _;
                        let kind = formularly_ole::protocol::PreviewKind::sniff(&bytes).as_str().to_string();
                        out.insert(
                            "preview".to_string(),
                            json!({
                                "kind": kind,
                                "bytes": bytes.len(),
                                "base64": base64::engine::general_purpose::STANDARD.encode(&bytes),
                            }),
                        );
                    }
                }
                let wmf_file = value
                    .get("previewWmfFile")
                    .and_then(Value::as_str)
                    .filter(|name| ole_safe_file_name(name))
                    .unwrap_or(formularly_ole::session::RESULT_PREVIEW_WMF_FILE);
                if let Ok(bytes) = std::fs::read(dir.join(wmf_file)) {
                    if !bytes.is_empty() {
                        use base64::Engine as _;
                        out.insert(
                            "preview_wmf".to_string(),
                            json!({
                                "kind": "wmf",
                                "bytes": bytes.len(),
                                "base64": base64::engine::general_purpose::STANDARD.encode(&bytes),
                            }),
                        );
                    }
                }
            }
            let out_value = Value::Object(out);
            if wants_manifest {
                return ole_manifest_response(&out_value);
            }
            return HttpResponse::json(200, &out_value);
        }
        if action == "result" && req.method == "POST" {
            let content_type = req.header("content-type").unwrap_or("");
            if !content_type.to_ascii_lowercase().starts_with("application/json") {
                return ole_error(415, "unsupported_media_type", "Content-Type must be application/json");
            }
            let (dir, owned) = match ctx.ole.lock() {
                Ok(ole) => match ole_find(&ole, session_id) {
                    Some(record) => (record.dir.clone(), record.owned),
                    None => return ole_error(404, "unknown_session", "The editing session is unknown or has expired"),
                },
                Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
            };
            let body = match json_body(req) {
                Ok(value) => value,
                Err(error) => return ole_error(400, "invalid_json", &error.message),
            };
            let status = body
                .get("status")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_ascii_lowercase();
            let outcome = match status.as_str() {
                "saved" | "updated" | "ok" => {
                    let Some(equation) = body.get("equation") else {
                        return ole_error(422, "missing_equation", "A saved result needs an 'equation' object");
                    };
                    if !equation.is_object() {
                        return ole_error(422, "invalid_equation", "Field 'equation' must be a JSON object");
                    }
                    let mut payload = equation.clone();
                    let problems = formularly_ole::oleobject::validate_payload(&payload);
                    if !problems.is_empty() {
                        return HttpResponse::json(
                            422,
                            &json!({
                                "ok": false, "code": "invalid_equation",
                                "error": problems.join("; "), "details": problems,
                            }),
                        );
                    }
                    let sent_preview = match ole_decode_preview(&body) {
                        Ok(preview) => preview,
                        Err(message) => return ole_error(422, "invalid_preview", &message),
                    };
                    // The embedded object is drawn by the container from a vector
                    // metafile: render the EMF and the classic WMF from the edited
                    // payload. A bitmap from the editor is kept only when the
                    // vector picture cannot be produced.
                    let (preview, preview_wmf) = match ctx.engine() {
                        Ok(engine) => match ole_render_pictures_sized(&engine, &mut payload) {
                            Ok(pictures) => (Some(pictures.emf), pictures.wmf),
                            Err(error) => {
                                eprintln!(
                                    "formularly: the edited equation picture could not be rendered as EMF ({error}); keeping the picture sent by the editor"
                                );
                                (sent_preview, None)
                            }
                        },
                        Err(_) => (sent_preview, None),
                    };
                    let payload_text = crate::payload::canonical_json(&payload);
                    let _ = std::fs::write(dir.join("result-payload.json"), payload_text.as_bytes());
                    formularly_ole::session::EditOutcome::Updated { payload, preview, preview_wmf }
                }
                "cancelled" | "canceled" => formularly_ole::session::EditOutcome::Cancelled,
                "unchanged" | "noop" | "closed" => formularly_ole::session::EditOutcome::Unchanged,
                "failed" | "error" => {
                    let message = body
                        .get("error")
                        .and_then(Value::as_str)
                        .unwrap_or("the editor reported a failure")
                        .to_string();
                    formularly_ole::session::EditOutcome::Failed(message)
                }
                other => {
                    return ole_error(
                        422,
                        "unknown_status",
                        &format!("Unknown result status {other:?} (expected saved, cancelled, unchanged or failed)"),
                    )
                }
            };
            // An Update sent while the editor stays open (Word or PowerPoint's own
            // object server waits on this session): hand it over as one update
            // and keep the session, so the user can update again any time.
            let keep_open = !owned
                && body.get("keep_open").and_then(Value::as_bool).unwrap_or(false)
                && matches!(outcome, formularly_ole::session::EditOutcome::Updated { .. });
            if keep_open {
                static UPDATE_COUNTER: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
                let millis = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|elapsed| elapsed.as_millis() as u64)
                    .unwrap_or(0);
                let count = UPDATE_COUNTER.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
                let seq = millis.saturating_mul(1000).saturating_add(count % 1000);
                if let Err(error) = formularly_ole::session::write_update(&dir, seq, &outcome) {
                    return ole_error(500, "result_not_written", &format!("cannot write the update document: {error}"));
                }
                return HttpResponse::json(
                    200,
                    &json!({ "ok": true, "session_id": session_id, "status": "saved", "keep_open": true }),
                );
            }
            if let Err(error) = formularly_ole::session::write_result(&dir, &outcome) {
                return ole_error(500, "result_not_written", &format!("cannot write the result document: {error}"));
            }
            if let Ok(mut ole) = ctx.ole.lock() {
                ole.sessions.retain(|item| item.id != session_id);
                ole.completed
                    .retain(|item| item.id != session_id && now - item.created_at < OLE_SESSION_MAX_AGE);
                ole.completed.push(CompletedOleSession {
                    id: session_id.to_string(),
                    dir: dir.clone(),
                    created_at: now,
                    owned,
                });
            }
            let (preview_bytes, preview_kind) = match &outcome {
                formularly_ole::session::EditOutcome::Updated { preview: Some(bytes), .. } => (
                    bytes.len(),
                    formularly_ole::protocol::PreviewKind::sniff(bytes).as_str().to_string(),
                ),
                _ => (0, String::new()),
            };
            let preview_wmf_bytes = match &outcome {
                formularly_ole::session::EditOutcome::Updated { preview_wmf: Some(bytes), .. } => bytes.len(),
                _ => 0,
            };
            return HttpResponse::json(
                200,
                &json!({
                    "ok": true, "session_id": session_id,
                    "status": match &outcome {
                        formularly_ole::session::EditOutcome::Updated { .. } => "saved",
                        formularly_ole::session::EditOutcome::Cancelled => "cancelled",
                        formularly_ole::session::EditOutcome::Unchanged => "unchanged",
                        formularly_ole::session::EditOutcome::Failed(_) => "failed",
                    },
                    "preview_bytes": preview_bytes,
                    "preview_kind": preview_kind,
                    "preview_wmf_bytes": preview_wmf_bytes,
                    "result": dir.join(formularly_ole::session::RESULT_FILE).to_string_lossy(),
                }),
            );
        }
        if action.is_empty() && req.method == "DELETE" {
            if !bearer_ok(req, &ctx.token) {
                return ole_error(401, "authentication_failed", "Missing or invalid bearer token");
            }
            let (found, removed_dir) = match ctx.ole.lock() {
                Ok(mut ole) => {
                    let mut found = false;
                    let mut dir = None;
                    if let Some(index) = ole.sessions.iter().position(|item| item.id == session_id) {
                        let record = ole.sessions.remove(index);
                        found = true;
                        if record.owned {
                            dir = Some(record.dir);
                        }
                    }
                    if let Some(index) = ole.completed.iter().position(|item| item.id == session_id) {
                        let record = ole.completed.remove(index);
                        found = true;
                        if record.owned && dir.is_none() {
                            dir = Some(record.dir);
                        }
                    }
                    (found, dir)
                }
                Err(_) => return ole_error(500, "lock_failed", "the editing session list is unavailable"),
            };
            if let Some(dir) = removed_dir {
                let _ = std::fs::remove_dir_all(dir);
            }
            return HttpResponse::json(200, &json!({ "ok": true, "session_id": session_id, "removed": found }));
        }
    }
    ole_error(404, "not_found", "Unknown editing session endpoint")
}

fn own_page_error(error: formularly_core::own_page::OwnPageError) -> HttpResponse {
    HttpResponse::json(
        error.status(),
        &json!({ "ok": false, "code": error.code(), "error": error.message() }),
    )
}

fn handle_api(ctx: &ServerContext, req: &HttpRequest) -> HttpResponse {
    let path = req.path.as_str();
    // Every general /api/ route that changes state or reveals data belongs to
    // Formularly's own page. The open-link API performs its own origin, host
    // and CORS checks because Office add-ins on allowed local origins call it;
    // the handoff API is checked before this function is reached.
    if path.starts_with("/api/") && !path.starts_with("/api/open/") {
        if let Err(error) = formularly_core::own_page::check_request(
            req.method.as_str(),
            &ctx.scheme,
            ctx.port,
            req.header("host"),
            |name| req.header(name).map(str::to_string),
            bearer_ok(req, &ctx.token),
        ) {
            return own_page_error(error);
        }
    }
    if path == "/api/desktop/focus" {
        if req.method != "POST" {
            return desktop_error(405, "method_not_allowed", "Use POST to open a focus window");
        }
        return handle_desktop_focus(ctx, req);
    }
    if path == "/api/desktop/status" {
        if req.method != "GET" && req.method != "HEAD" {
            return desktop_error(405, "method_not_allowed", "Use GET for the desktop status");
        }
        return HttpResponse::json(200, &desktop_status_value(ctx));
    }
    if path.starts_with("/api/open/") {
        return handle_open(ctx, req);
    }
    if path == "/api/clipboard/copy" {
        return handle_clipboard_copy(ctx, req);
    }
    if path == "/api/clipboard/text" {
        return handle_clipboard_text(ctx, req);
    }
    if path == "/api/clipboard/equation" {
        return handle_clipboard_equation(ctx, req);
    }
    if path.starts_with("/api/automation/") {
        return handle_automation(ctx, req);
    }
    if path.starts_with("/api/ole/") {
        return handle_ole(ctx, req);
    }
    if path == "/api/shutdown" {
        if req.method != "POST" {
            return HttpResponse::json(
                405,
                &json!({ "ok": false, "code": "method_not_allowed", "error": "Use POST to stop the service" }),
            );
        }
        if !bearer_ok(req, &ctx.token) {
            return HttpResponse::json(
                401,
                &json!({ "ok": false, "code": "authentication_failed", "error": "Missing or invalid bearer token" }),
            );
        }
        // The main loop leaves within one poll interval and removes the
        // instance state file on its way out.
        STOP_SIGNAL.store(true, Ordering::SeqCst);
        return HttpResponse::json(200, &json!({ "ok": true, "status": "shutting_down" }));
    }
    match (req.method.as_str(), path) {
        ("GET" | "HEAD", "/api/health") | ("GET" | "HEAD", "/health") => HttpResponse::json(
            200,
            &json!({
                "ok": true,
                "name": "Formularly",
                "version": PRODUCT_VERSION,
                "tools": crate::mcp::tool_count(),
                "mcp": { "name": crate::mcp::SERVER_NAME, "version": PRODUCT_VERSION },
                "capabilities": {
                    "engine": "quickjs",
                    "png": true,
                    "tdl": true,
                    "own_equations": true,
                    "word_equations": true,
                    "png_backend": "resvg",
                    "ole_sessions": true,
                    "open_links": true
                }
            }),
        ),
        ("GET", "/api/tools") => HttpResponse::json(
            200,
            &json!({ "ok": true, "tools": crate::mcp::tool_definitions() }),
        ),
        ("POST", "/api/tools/call") | ("POST", "/api/tools") => {
            let body = match json_body(req) {
                Ok(value) => value,
                Err(error) => return api_error(400, &error.message),
            };
            let Some(name) = body.get("name").and_then(Value::as_str) else {
                return api_error(400, "Missing 'name'");
            };
            let args = body
                .get("arguments")
                .or_else(|| body.get("args"))
                .cloned()
                .unwrap_or_else(|| json!({}));
            let engine = match ctx.engine() {
                Ok(engine) => engine,
                Err(error) => return api_error(500, &error.message),
            };
            HttpResponse::json(200, &crate::mcp::api_tool_call(&engine, name, &args))
        }
        ("POST", "/api/export/docx") => handle_export(ctx, "docx", req),
        ("POST", "/api/export/pptx") => handle_export(ctx, "pptx", req),
        ("POST", "/api/export/svg") => handle_export(ctx, "svg", req),
        ("POST", "/api/export/png") => handle_export(ctx, "png", req),
        ("POST", "/api/equation/update") => handle_equation_update(ctx, req),
        ("GET", "/api/presets") => {
            let names = ctx.site.list_presets();
            HttpResponse::json(200, &json!({ "ok": true, "presets": names }))
        }
        _ => {
            if path.starts_with("/api/") {
                api_error(404, "Not found")
            } else if req.method == "GET" || req.method == "HEAD" {
                serve_static(ctx, req)
            } else {
                api_error(405, "Method not allowed")
            }
        }
    }
}

fn handle_connection<S: Read + Write>(stream: &mut S, ctx: &Arc<ServerContext>) {
    let request = match read_request(stream) {
        Ok(Some(request)) => request,
        _ => return,
    };
    LAST_ACTIVITY.store(epoch_secs(), Ordering::SeqCst);
    let include_body = request.method != "HEAD";
    if request.path.starts_with(crate::handoff::HANDOFF_API_PREFIX) {
        let response = ctx.handoff.dispatch(&request);
        let _ = crate::handoff::write_response(stream, response, include_body);
        let _ = stream.flush();
        return;
    }
    let mut response = handle_api(ctx, &request);
    if request.path.starts_with("/api/") {
        let has_header = |response: &HttpResponse, name: &str| {
            response
                .headers
                .iter()
                .any(|(key, _)| key.eq_ignore_ascii_case(name))
        };
        if !has_header(&response, "Cache-Control") {
            response.headers.push(("Cache-Control".to_string(), "no-store".to_string()));
        }
        if !has_header(&response, "X-Content-Type-Options") {
            response.headers.push(("X-Content-Type-Options".to_string(), "nosniff".to_string()));
        }
    }
    let _ = response.write_to(stream, include_body);
    let _ = stream.flush();
}

fn bind_listener(host: &str, port: u16) -> CliResult<TcpListener> {
    TcpListener::bind((host, port))
        .map_err(|error| CliError::failure(format!("cannot listen on {host}:{port}: {error}")))
}

/// Start a server in a background thread and return its handle.
pub fn start_server(options: ServeOptions) -> CliResult<ServerHandle> {
    let root = paths::find_root(options.app_dir.as_deref().or(options.repo_dir.as_deref()))
        .ok_or_else(|| CliError::failure("application files not found (looked for app/index.html)"))?;
    let app_dir = if root.join("app").join("index.html").is_file() {
        root.join("app")
    } else {
        root.clone()
    };
    let repo_dir = options
        .repo_dir
        .as_deref()
        .map(PathBuf::from)
        .filter(|path| path.exists())
        .unwrap_or_else(|| root.clone());

    let listener = match bind_listener(&options.host, options.port) {
        Ok(listener) => listener,
        Err(_) if !options.port_explicit && options.port != 0 => {
            if let Some(state) = discover_instance(options.state_dir.as_deref()) {
                return Err(CliError::with_code(
                    0,
                    format!("ALREADY_RUNNING {} {}", state.base_url(), state.version),
                ));
            }
            bind_listener(&options.host, 0)?
        }
        Err(error) => return Err(error),
    };
    let bound_port = listener
        .local_addr()
        .map(|address| address.port())
        .unwrap_or(options.port);
    let scheme = if options.https { "https" } else { "http" }.to_string();

    let tls_config = if options.https {
        let dir = paths::cert_dir();
        let info = crate::office::ensure_certificate(&dir, 397, false)?;
        let cert_pem = std::fs::read(&info.cert)
            .map_err(|error| CliError::failure(format!("cannot read certificate: {error}")))?;
        let key_pem = std::fs::read(&info.key)
            .map_err(|error| CliError::failure(format!("cannot read private key: {error}")))?;
        Some(crate::tls::server_config(&cert_pem, &key_pem)?)
    } else {
        None
    };

    let instance_id = random_hex(16);
    let token = random_token();
    let state_dir = paths::runtime_dir(options.state_dir.as_deref());
    let state_path = write_instance_state(&state_dir, &instance_id, &options.host, bound_port, &scheme, &token)?;

    let stop = Arc::new(AtomicBool::new(false));
    let site = StaticSite {
        app_dir: app_dir.clone(),
        office_dir: repo_dir.join("office"),
        data_dir: repo_dir.join("data"),
    };
    let handoff = crate::handoff::HandoffContext::new(
        &options.host,
        bound_port,
        &scheme,
        &instance_id,
        &token,
        vec![state_dir.clone()],
        stop.clone(),
    );
    let config_dir = formularly_server::settings::config_dir(false);
    let open_broker = formularly_server::OpenBroker::isolated(config_dir, state_dir.clone());
    let mut open_api = formularly_server::OpenApi::new(open_broker);
    // This process is the local service itself: `/api/open/launch` returns
    // the web address for the pane to open instead of forwarding to a socket
    // listener of another instance.
    open_api.forward_to_instance = false;
    let edit_root = state_dir.join("ole-edit");
    let context = Arc::new(ServerContext {
        port: bound_port,
        scheme: scheme.clone(),
        site,
        instance_id: instance_id.clone(),
        token: token.clone(),
        engine: Mutex::new(None),
        handoff,
        ole: Mutex::new(OleState::default()),
        open_api,
        edit_root,
        runtime_dir: state_dir.clone(),
    });
    let thread_stop = stop.clone();
    let thread_ctx = context.clone();
    let _ = listener.set_nonblocking(true);
    let thread = std::thread::Builder::new()
        .name("formularly-server".to_string())
        .spawn(move || loop {
            if thread_stop.load(Ordering::SeqCst) || STOP_SIGNAL.load(Ordering::SeqCst) {
                break;
            }
            match listener.accept() {
                Ok((stream, _)) => {
                    let _ = stream.set_nonblocking(false);
                    let _ = stream.set_nodelay(true);
                    let _ = stream.set_read_timeout(Some(Duration::from_secs(15)));
                    let _ = stream.set_write_timeout(Some(Duration::from_secs(15)));
                    let ctx = thread_ctx.clone();
                    let tls = tls_config.clone();
                    std::thread::spawn(move || {
                        let mut stream = stream;
                        if let Some(config) = tls {
                            if let Ok(mut tls_stream) = crate::tls::accept(config, stream) {
                                handle_connection(&mut tls_stream, &ctx);
                                tls_stream.conn.send_close_notify();
                                let _ = std::io::Write::flush(&mut tls_stream);
                            }
                        } else {
                            handle_connection(&mut stream, &ctx);
                            // Send the final FIN explicitly so a client reading
                            // until end of stream sees a complete response on
                            // every platform (Windows aborts the connection when
                            // the handle closes with unread data otherwise).
                            let _ = std::net::TcpStream::shutdown(&stream, std::net::Shutdown::Write);
                        }
                    });
                }
                Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                    std::thread::sleep(Duration::from_millis(12));
                }
                Err(_) => break,
            }
        })
        .map_err(|error| CliError::failure(format!("cannot start server thread: {error}")))?;

    // Optional MCP HTTP listener on its own port.
    let mut mcp_listener_handle = None;
    let mut mcp_bound_port = None;
    if let Some(mcp_port) = options.mcp_port {
        let mcp_listener = bind_listener(&options.host, mcp_port)?;
        mcp_bound_port = mcp_listener.local_addr().map(|address| address.port()).ok();
        let _ = mcp_listener.set_nonblocking(true);
        let listener = Arc::new(mcp_listener);
        mcp_listener_handle = Some(listener.clone());
        let stop_flag = stop.clone();
        std::thread::spawn(move || {
            let mut engine: Option<Engine> = None;
            loop {
                if stop_flag.load(Ordering::SeqCst) || STOP_SIGNAL.load(Ordering::SeqCst) {
                    break;
                }
                match listener.accept() {
                    Ok((mut stream, _)) => {
                        let _ = stream.set_nonblocking(false);
                        let _ = stream.set_read_timeout(Some(Duration::from_secs(15)));
                        let _ = stream.set_nodelay(true);
                        if let Ok(Some(request)) = read_request(&mut stream) {
                            let response = crate::mcp::handle_http_protected(
                                &mut engine,
                                &request,
                                "http",
                                mcp_bound_port.unwrap_or(mcp_port),
                            );
                            let _ = response.write_to(&mut stream, request.method != "HEAD");
                            let _ = stream.flush();
                            let _ = std::net::TcpStream::shutdown(&stream, std::net::Shutdown::Write);
                        }
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        std::thread::sleep(Duration::from_millis(15));
                    }
                    Err(_) => break,
                }
            }
        });
    }

    Ok(ServerHandle {
        host: options.host,
        port: bound_port,
        scheme,
        instance_id,
        token,
        stop,
        thread: Some(thread),
        state_path: Some(state_path),
        mcp_listener: mcp_listener_handle,
        mcp_port: mcp_bound_port,
    })
}

/// True when the environment asks for no browser windows at all.
fn browser_env_disabled(value: Option<&str>) -> bool {
    match value.map(str::trim) {
        Some(text) => !text.is_empty() && text != "0" && !text.eq_ignore_ascii_case("false"),
        None => false,
    }
}

pub(crate) fn browser_suppressed() -> bool {
    browser_env_disabled(std::env::var("FORMULARLY_NO_BROWSER").ok().as_deref())
}

/// Whether a server should open the app in the default browser. The browser
/// only opens when `--open` was given, `--no-browser` was not given, the
/// server is not quiet, and `FORMULARLY_NO_BROWSER` is not set.
fn should_open_browser(open_requested: bool, quiet: bool) -> bool {
    open_requested && !quiet && !browser_suppressed()
}

pub fn open_url(url: &str) -> bool {
    if browser_suppressed() {
        return false;
    }
    let (program, args): (&str, Vec<&str>) = if cfg!(target_os = "macos") {
        ("open", vec![url])
    } else if cfg!(windows) {
        ("cmd", vec!["/C", "start", "", url])
    } else {
        ("xdg-open", vec![url])
    };
    let mut command = std::process::Command::new(program);
    command
        .args(args)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000);
    }
    command.spawn().is_ok()
}

/// Show `url` in Formularly's native window host.
///
/// `action` selects whether an open window is reused (`Open`), a new window is
/// always created (`OpenNew`) or an existing window is only brought forward
/// (`Focus`). `shutdown_on_exit` asks the host to stop the local service when
/// its last window closes. A missing web view or window program returns an
/// explicit error; no browser is started as a fallback.
pub fn open_native_window(
    url: &str,
    state_dir: Option<&str>,
    action: formularly_window_ipc::WindowAction,
    shutdown_on_exit: bool,
) -> Result<formularly_window_ipc::LaunchedWindow, String> {
    let runtime_dir = paths::runtime_dir(state_dir);
    let current_exe = std::env::current_exe().ok();
    let override_program = std::env::var("FORMULARLY_WINDOW_BINARY").ok();
    let mut request = formularly_window_ipc::ControlRequest::action(action);
    request.url = Some(url.to_string());
    request.shutdown_on_exit = Some(shutdown_on_exit);
    formularly_window_ipc::open_window(
        &runtime_dir,
        current_exe.as_deref(),
        override_program.as_deref(),
        request,
        formularly_window_ipc::READY_TIMEOUT,
    )
}

/// Open the editor in its own application window. Returns false when the
/// native window could not be shown; callers report the error from
/// [`open_native_window`] when they need the reason.
pub fn open_editor_window(url: &str) -> bool {
    open_native_window(url, None, formularly_window_ipc::WindowAction::OpenNew, false).is_ok()
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{SERVE_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("serve", args);
    let host = reader.value(&["--host"])?.unwrap_or_else(|| "127.0.0.1".to_string());
    let port_value = reader.value(&["--port"])?;
    let port_explicit = port_value.is_some();
    let port = match &port_value {
        Some(value) => value
            .parse::<u16>()
            .map_err(|_| CliError::usage(format!("serve: --port must be a number, got {value:?}")))?,
        None => 8000,
    };
    let https = reader.flag(&["--https"])?;
    let open_flag = reader.flag(&["--open"])?;
    let no_browser = reader.flag(&["--no-browser", "--no-window"])?;
    let _browser = reader.flag(&["--browser"])?;
    let new_instance = reader.flag(&["--new-instance"])?;
    let mcp_port = match reader.value(&["--mcp-port"])? {
        Some(value) => Some(
            value
                .parse::<u16>()
                .map_err(|_| CliError::usage(format!("serve: --mcp-port must be a number, got {value:?}")))?,
        ),
        None => None,
    };
    let quiet = reader.flag(&["--quiet"])?;
    // Started as the application: open the editor in Formularly's own
    // native window.
    let app_window = reader.flag(&["--app-window"])?;
    let exit_when_idle = match reader.value(&["--exit-when-idle"])? {
        Some(value) => Some(
            value
                .parse::<u64>()
                .ok()
                .filter(|secs| *secs > 0)
                .ok_or_else(|| CliError::usage(format!("serve: --exit-when-idle must be a positive number of seconds, got {value:?}")))?,
        ),
        None => None,
    };
    let selftest = reader.flag(&["--selftest"])?;
    let version = reader.flag(&["--version", "-V"])?;
    let app_dir = reader.value(&["--app-dir"])?;
    let repo_dir = reader.value(&["--repo"])?;
    let state_dir = reader.value(&["--state-dir"])?;
    let positionals = reader.positionals()?;
    if !positionals.is_empty() {
        return Err(CliError::usage(format!("serve: unexpected argument: {}", positionals[0])));
    }
    reader.finish()?;
    if version {
        println!("{}", crate::version_line());
        return Ok(0);
    }
    if selftest {
        return crate::selftest::run(&[]);
    }

    // Reuse a live instance when no explicit port was requested.
    if !new_instance && !port_explicit {
        if let Some(state) = discover_instance(state_dir.as_deref()) {
            let url = format!("{}/", state.base_url());
            println!("Formularly {PRODUCT_VERSION} is already running at {url}");
            if should_open_browser(open_flag && !no_browser, quiet) {
                if app_window {
                    if let Err(message) =
                        open_native_window(&url, state_dir.as_deref(), formularly_window_ipc::WindowAction::Focus, false)
                    {
                        eprintln!("error: {message}");
                        return Ok(1);
                    }
                } else {
                    let _ = open_url(&url);
                }
            }
            return Ok(0);
        }
    }

    let options = ServeOptions {
        host,
        port,
        https,
        open_browser: open_flag && !no_browser,
        mcp_port,
        quiet,
        app_dir,
        repo_dir,
        state_dir,
        new_instance,
        port_explicit,
    };
    let handle = match start_server(options.clone()) {
        Ok(handle) => handle,
        Err(error) if error.code == 0 && error.message.starts_with("ALREADY_RUNNING ") => {
            let mut parts = error.message.split_whitespace();
            let _ = parts.next();
            let url = parts.next().unwrap_or("");
            let version = parts.next().unwrap_or(PRODUCT_VERSION);
            let base = format!("{}/", url.trim_end_matches('/'));
            println!("Formularly {version} is already running at {base}");
            if should_open_browser(options.open_browser, options.quiet) {
                if app_window {
                    if let Err(message) =
                        open_native_window(&base, options.state_dir.as_deref(), formularly_window_ipc::WindowAction::Focus, false)
                    {
                        eprintln!("error: {message}");
                        return Ok(1);
                    }
                } else {
                    let _ = open_url(&base);
                }
            }
            return Ok(0);
        }
        Err(error) => return Err(error),
    };
    let url = handle.url();
    if !quiet {
        println!("Formularly {PRODUCT_VERSION} -> {url}");
        println!("  MCP tools: {} | API: /api/health", crate::mcp::tool_count());
        if let Some(mcp_port) = handle.mcp_port {
            println!("  MCP HTTP endpoint: http://{}:{}/mcp", options.host, mcp_port);
        }
        if options.https {
            println!("  HTTPS uses a self-signed development certificate (accept the browser warning).");
        }
    }
    let _ = std::io::stdout().flush();
    let mut window_child: Option<std::process::Child> = None;
    if should_open_browser(options.open_browser, options.quiet) {
        if app_window {
            match open_native_window(&url, options.state_dir.as_deref(), formularly_window_ipc::WindowAction::Open, false) {
                Ok(launched) => {
                    window_child = launched.child;
                }
                Err(message) => {
                    eprintln!("error: {message}");
                    handle.shutdown();
                    return Ok(1);
                }
            }
        } else {
            let _ = open_url(&url);
        }
    }
    install_signal_handlers();
    STOP_SIGNAL.store(false, Ordering::SeqCst);
    LAST_ACTIVITY.store(epoch_secs(), Ordering::SeqCst);
    let mut exit_code = 0;
    while !STOP_SIGNAL.load(Ordering::SeqCst) {
        if let Some(child) = window_child.as_mut() {
            match child.try_wait() {
                Ok(Some(status)) => {
                    window_child = None;
                    if !status.success() {
                        let message = std::fs::read_to_string(formularly_window_ipc::error_path(&paths::runtime_dir(
                            options.state_dir.as_deref(),
                        )))
                        .ok()
                        .map(|text| text.trim().to_string())
                        .filter(|text| !text.is_empty())
                        .unwrap_or_else(|| {
                            format!(
                                "The Formularly window program stopped (exit code {}).",
                                status.code().map(|code| code.to_string()).unwrap_or_else(|| "unknown".to_string())
                            )
                        });
                        eprintln!("error: {message}");
                        exit_code = 1;
                    }
                    break;
                }
                _ => {}
            }
        }
        std::thread::sleep(Duration::from_millis(80));
        if let Some(limit) = exit_when_idle {
            if epoch_secs().saturating_sub(LAST_ACTIVITY.load(Ordering::SeqCst)) >= limit {
                break;
            }
        }
    }
    if let Some(mut child) = window_child.take() {
        let _ = child.kill();
        let _ = child.wait();
    }
    handle.shutdown();
    Ok(exit_code)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adapts_static_requests_and_responses() {
        let request = HttpRequest {
            method: "GET".to_string(),
            target: "/data/symbols.json?v=1".to_string(),
            path: "/data/symbols.json".to_string(),
            query: "v=1".to_string(),
            headers: vec![("Range".to_string(), "bytes=0-3".to_string())],
            body: Vec::new(),
        };
        let adapted = to_static_request(&request);
        assert_eq!(adapted.method, "GET");
        assert_eq!(adapted.path, "/data/symbols.json");
        assert_eq!(adapted.query, "v=1");
        assert_eq!(adapted.header("range"), Some("bytes=0-3"));

        let mut response = server_http::Response::bytes(206, "application/json; charset=utf-8", b"{\"a\":1}".to_vec());
        response.headers.set("Content-Range", "bytes 0-6/7");
        let converted = from_static_response(response);
        assert_eq!(converted.status, 206);
        assert_eq!(converted.body, b"{\"a\":1}");
        assert!(converted
            .headers
            .iter()
            .any(|(name, value)| name == "content-range" && value == "bytes 0-6/7"));
    }

    #[test]
    fn sanitises_download_names() {
        assert_eq!(sanitize_filename("My Equation!", "docx"), "My_Equation_.docx");
        assert_eq!(sanitize_filename("", "png"), "equation.png");
        assert_eq!(sanitize_filename("../../etc/passwd", "svg"), "______etc_passwd.svg");
    }

    #[test]
    fn export_titles_fall_back_when_the_value_is_raw_latex_or_empty() {
        assert_eq!(document_title("Quadratic formula"), "Quadratic formula");
        assert_eq!(document_title("  Basel problem  "), "Basel problem");
        assert_eq!(document_title(""), "Equation");
        assert_eq!(document_title("   "), "Equation");
        assert_eq!(document_title(r"-\int_{-\infty }^{\infty } e^{-x^{2}}\,dx=\sqrt{\pi }"), "Equation");
        assert_eq!(document_title("x^{2}+1"), "Equation");
    }

    #[test]
    fn edited_equations_get_a_vector_emf_picture() {
        let engine = Engine::new().unwrap();
        let request = EquationRequest {
            latex: Some("\\frac{1}{2}".to_string()),
            ..EquationRequest::default()
        };
        let built = build_equation(&engine, &request, 12.0, DEFAULT_DPI, crate::engine::DEFAULT_COLOR).unwrap();
        let payload = built.payload.clone();
        let emf = ole_render_emf(&engine, &payload).unwrap();
        assert_eq!(
            formularly_ole::protocol::PreviewKind::sniff(&emf),
            formularly_ole::protocol::PreviewKind::Emf
        );
        let file = formularly_picture::emf::EmfFile::parse(&emf).unwrap();
        assert!(file.header.handles >= 2, "handle table reserves index 0");
        assert!(file.formularly_comment().unwrap().is_some(), "payload travels in the EMF comment");
        // Every created object fits in the declared handle table.
        file.validate_handles().unwrap();
    }

    #[test]
    fn stale_instance_state_is_ignored() {
        let nanos = std::time::SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("formularly-stale-{}-{nanos}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let stale = json!({
            "format": "formularly-instance-v1",
            "version": PRODUCT_VERSION,
            "instance_id": "stale-instance-id",
            "pid": u32::MAX,
            "host": "127.0.0.1",
            "port": port,
            "scheme": "http",
            "token": "stale-token-0123456789abcdef",
        });
        let path = dir.join("instance.json");
        std::fs::write(&path, serde_json::to_vec(&stale).unwrap()).unwrap();
        // The file is readable, but ping fails, so it is not a running server.
        assert!(read_instance_state(Some(dir.to_str().unwrap())).is_some());
        assert!(discover_instance(Some(dir.to_str().unwrap())).is_none());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn browser_opening_is_opt_in_and_can_be_disabled() {
        // Reusing a running server does not open a browser unless --open was given.
        assert!(!should_open_browser(false, false));
        assert!(!should_open_browser(true, true));
        assert!(browser_env_disabled(Some("1")));
        assert!(browser_env_disabled(Some(" true ")));
        assert!(!browser_env_disabled(Some("0")));
        assert!(!browser_env_disabled(Some("false")));
        assert!(!browser_env_disabled(Some("")));
        assert!(!browser_env_disabled(None));
    }
}
