//! Single-instance lock, instance record and loopback IPC for the desktop
//! shell.
//!
//! The first Formularly window takes an exclusive lock on a per-user lock file
//! and listens on a loopback TCP port with a random 256-bit secret. It writes
//! the port and secret into a private instance record. Later launches (a
//! double-click, a `formularly://` link, a `.eqe` file) read the record, send
//! one line of JSON with the secret and the open request, and exit, so the
//! running window opens the equation instead of a second copy starting.
//!
//! Loopback TCP is used on every system so one implementation covers Linux,
//! macOS and Windows; the listener only accepts connections from the local
//! machine and rejects any request without the per-instance secret.

use crate::settings::{self, Env, Platform};
use base64::Engine as _;
use serde::{Deserialize, Serialize};
use std::fs::{self, File, OpenOptions, TryLockError};
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const SERVICE_NAME: &str = "formularly-desktop";
pub const PROTOCOL_VERSION: u32 = 1;
pub const RECORD_VERSION: u32 = 1;
pub const MAX_REQUEST_BYTES: usize = 1_048_576;
pub const CONNECT_TIMEOUT: Duration = Duration::from_secs(3);

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InstanceError {
    pub message: String,
}

impl InstanceError {
    pub fn new(message: impl Into<String>) -> Self {
        InstanceError { message: message.into() }
    }

    fn io(action: &str, error: io::Error) -> Self {
        InstanceError::new(format!("{action}: {error}"))
    }
}

impl std::fmt::Display for InstanceError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for InstanceError {}

/// State of the running window, stored in the runtime folder.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct InstanceRecord {
    pub version: u32,
    pub service: String,
    pub protocol: u32,
    pub pid: u32,
    pub port: u16,
    pub url: String,
    pub secret: String,
    pub started: u64,
    pub app_version: String,
}

impl InstanceRecord {
    pub fn new(port: u16, url: String, secret: String, app_version: String) -> Self {
        let started = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        InstanceRecord {
            version: RECORD_VERSION,
            service: SERVICE_NAME.to_string(),
            protocol: PROTOCOL_VERSION,
            pid: std::process::id(),
            port,
            url,
            secret,
            started,
            app_version,
        }
    }

    pub fn address(&self) -> SocketAddr {
        SocketAddr::from(([127, 0, 0, 1], self.port))
    }
}

/// Random URL-safe secret for the IPC channel.
pub fn new_secret() -> Result<String, InstanceError> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|e| InstanceError::new(format!("Could not read random bytes: {e}")))?;
    Ok(base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(bytes))
}

pub fn instance_path(env: &Env, platform: Platform) -> PathBuf {
    settings::runtime_dir(env, platform).join(settings::INSTANCE_FILE)
}

pub fn lock_path(env: &Env, platform: Platform) -> PathBuf {
    settings::runtime_dir(env, platform).join(settings::INSTANCE_LOCK_FILE)
}

/// Read the instance record. A missing file is `Ok(None)`; a malformed record
/// is an error so the caller can replace it.
pub fn read_record(path: &Path) -> Result<Option<InstanceRecord>, InstanceError> {
    let text = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(InstanceError::io("Could not read the instance record", e)),
    };
    let record: InstanceRecord = serde_json::from_str(&text)
        .map_err(|e| InstanceError::new(format!("Instance record is not valid JSON: {e}")))?;
    if record.service != SERVICE_NAME {
        return Err(InstanceError::new("Instance record belongs to another service"));
    }
    if record.protocol != PROTOCOL_VERSION {
        return Err(InstanceError::new("Instance record uses another protocol version"));
    }
    if record.secret.is_empty() || record.port == 0 || !record.url.starts_with("http") {
        return Err(InstanceError::new("Instance record is incomplete"));
    }
    Ok(Some(record))
}

pub fn write_record(path: &Path, record: &InstanceRecord) -> Result<(), InstanceError> {
    let text = serde_json::to_string_pretty(record)
        .map_err(|e| InstanceError::new(format!("Could not encode the instance record: {e}")))?;
    settings::atomic_write(path, &format!("{text}\n"), 0o600)
        .map_err(|e| InstanceError::io("Could not write the instance record", e))
}

pub fn remove_record(path: &Path) {
    let _ = fs::remove_file(path);
}

/// Remove a record left behind by a process that no longer holds the lock.
pub fn cleanup_stale(instance_file: &Path, lock_file: &Path) -> bool {
    let guard = match InstanceLock::try_acquire(lock_file) {
        Ok(Some(guard)) => guard,
        _ => return false,
    };
    let existed = instance_file.exists();
    if existed {
        let _ = fs::remove_file(instance_file);
    }
    drop(guard);
    existed
}

/// Exclusive advisory lock on the per-user lock file.
pub struct InstanceLock {
    _file: File,
    pub path: PathBuf,
}

impl InstanceLock {
    pub fn try_acquire(path: &Path) -> Result<Option<InstanceLock>, InstanceError> {
        if let Some(parent) = path.parent() {
            settings::create_private_dir(parent)
                .map_err(|e| InstanceError::io("Could not create the runtime folder", e))?;
        }
        let mut options = OpenOptions::new();
        options.read(true).write(true).create(true).truncate(false);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let file = options
            .open(path)
            .map_err(|e| InstanceError::io("Could not open the instance lock", e))?;
        match file.try_lock() {
            Ok(()) => Ok(Some(InstanceLock { _file: file, path: path.to_path_buf() })),
            Err(TryLockError::WouldBlock) => Ok(None),
            Err(TryLockError::Error(e)) => Err(InstanceError::io("Could not lock the instance file", e)),
        }
    }

    pub fn acquire_with_timeout(
        path: &Path,
        timeout: Duration,
        poll: Duration,
    ) -> Result<Option<InstanceLock>, InstanceError> {
        let deadline = Instant::now() + timeout;
        loop {
            if let Some(lock) = InstanceLock::try_acquire(path)? {
                return Ok(Some(lock));
            }
            if Instant::now() >= deadline {
                return Ok(None);
            }
            thread::sleep(poll);
        }
    }
}

/// Request accepted by the running window.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
pub struct IpcRequest {
    /// `open`, `focus` or `ping`.
    pub action: String,
    /// Open link, equation file or focus tool name.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub arg: Option<String>,
    /// Optional identifier of the detached focus window (`&win=<id>`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub window: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub browser: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
pub struct IpcResponse {
    pub ok: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub url: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub opened: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

impl IpcResponse {
    pub fn ok() -> Self {
        IpcResponse { ok: true, ..Default::default() }
    }

    pub fn error(message: impl Into<String>) -> Self {
        IpcResponse { ok: false, error: Some(message.into()), ..Default::default() }
    }
}

#[derive(Serialize, Deserialize)]
struct IpcEnvelope {
    secret: String,
    #[serde(flatten)]
    request: IpcRequest,
}

fn secure_eq(left: &[u8], right: &[u8]) -> bool {
    if left.len() != right.len() {
        return false;
    }
    let mut diff = 0u8;
    for (a, b) in left.iter().zip(right) {
        diff |= a ^ b;
    }
    diff == 0
}

fn read_line_limited(stream: &mut impl Read, limit: usize) -> io::Result<Option<Vec<u8>>> {
    let mut buffer = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        let n = match stream.read(&mut chunk) {
            Ok(n) => n,
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(error),
        };
        if n == 0 {
            if buffer.is_empty() {
                return Ok(None);
            }
            return Ok(Some(buffer));
        }
        if let Some(pos) = chunk[..n].iter().position(|&b| b == b'\n') {
            buffer.extend_from_slice(&chunk[..pos]);
            return Ok(Some(buffer));
        }
        buffer.extend_from_slice(&chunk[..n]);
        if buffer.len() > limit {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "request too large"));
        }
    }
}

fn handle_connection<F>(mut stream: TcpStream, secret: &str, handler: &F)
where
    F: Fn(IpcRequest) -> IpcResponse,
{
    // Accepted sockets inherit the listener's non-blocking mode on Windows.
    let _ = stream.set_nonblocking(false);
    let _ = stream.set_read_timeout(Some(Duration::from_secs(3)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(3)));
    let response = match read_line_limited(&mut stream, MAX_REQUEST_BYTES) {
        Ok(Some(line)) => {
            let line = String::from_utf8_lossy(&line);
            match serde_json::from_str::<IpcEnvelope>(&line) {
                Ok(envelope) => {
                    if secure_eq(envelope.secret.as_bytes(), secret.as_bytes()) {
                        handler(envelope.request)
                    } else {
                        IpcResponse::error("Authentication failed")
                    }
                }
                Err(_) => IpcResponse::error("Malformed request"),
            }
        }
        Ok(None) => IpcResponse::error("Empty request"),
        Err(_) => IpcResponse::error("Request is too large"),
    };
    let mut text = serde_json::to_string(&response).unwrap_or_else(|_| "{\"ok\":false}".to_string());
    text.push('\n');
    let _ = stream.write_all(text.as_bytes());
    let _ = stream.flush();
}

/// Loopback listener that delivers open requests to the running window.
pub struct IpcServer {
    port: u16,
    stop: Arc<AtomicBool>,
    join: Option<JoinHandle<()>>,
}

impl IpcServer {
    pub fn start<F>(secret: String, handler: F) -> Result<IpcServer, InstanceError>
    where
        F: Fn(IpcRequest) -> IpcResponse + Send + Sync + 'static,
    {
        let listener = TcpListener::bind(("127.0.0.1", 0))
            .map_err(|e| InstanceError::io("Could not open the single-instance channel", e))?;
        let port = listener
            .local_addr()
            .map_err(|e| InstanceError::io("Could not read the single-instance address", e))?
            .port();
        listener
            .set_nonblocking(true)
            .map_err(|e| InstanceError::io("Could not configure the single-instance channel", e))?;
        let stop = Arc::new(AtomicBool::new(false));
        let stop_thread = stop.clone();
        let join = thread::Builder::new()
            .name("formularly-desktop-ipc".to_string())
            .spawn(move || {
                while !stop_thread.load(Ordering::SeqCst) {
                    match listener.accept() {
                        Ok((stream, _)) => handle_connection(stream, &secret, &handler),
                        Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                            thread::sleep(Duration::from_millis(20));
                        }
                        Err(_) => thread::sleep(Duration::from_millis(50)),
                    }
                }
            })
            .map_err(|e| InstanceError::io("Could not start the single-instance listener", e))?;
        Ok(IpcServer { port, stop, join: Some(join) })
    }

    pub fn port(&self) -> u16 {
        self.port
    }
}

impl Drop for IpcServer {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

/// Send one request to the running window.
pub fn forward_request(
    record: &InstanceRecord,
    request: &IpcRequest,
    timeout: Duration,
) -> Result<IpcResponse, InstanceError> {
    let mut stream = TcpStream::connect_timeout(&record.address(), timeout)
        .map_err(|e| InstanceError::io("Could not reach the running Formularly window", e))?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let envelope = IpcEnvelope { secret: record.secret.clone(), request: request.clone() };
    let mut text = serde_json::to_string(&envelope)
        .map_err(|e| InstanceError::new(format!("Could not encode the request: {e}")))?;
    text.push('\n');
    stream
        .write_all(text.as_bytes())
        .map_err(|e| InstanceError::io("Could not send the request", e))?;
    let _ = stream.flush();
    let line = match read_line_limited(&mut stream, MAX_REQUEST_BYTES) {
        Ok(Some(line)) => line,
        Ok(None) => return Err(InstanceError::new("The running window closed the connection")),
        Err(e) => return Err(InstanceError::io("Could not read the reply", e)),
    };
    serde_json::from_slice::<IpcResponse>(&line)
        .map_err(|e| InstanceError::new(format!("The running window sent an invalid reply: {e}")))
}

/// Result of trying to hand an open request to an already running window.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ForwardOutcome {
    Forwarded(IpcResponse),
    NotRunning,
}

fn send_request(
    instance_file: &Path,
    request: &IpcRequest,
    timeout: Duration,
) -> Result<ForwardOutcome, InstanceError> {
    let record = match read_record(instance_file) {
        Ok(Some(record)) => record,
        Ok(None) => return Ok(ForwardOutcome::NotRunning),
        Err(_) => return Ok(ForwardOutcome::NotRunning),
    };
    match forward_request(&record, request, timeout) {
        Ok(response) => Ok(ForwardOutcome::Forwarded(response)),
        Err(error) => {
            let not_running = ["Could not reach", "Connection refused", "os error 111", "os error 10061", "timed out"]
                .iter()
                .any(|needle| error.message.contains(needle));
            if not_running {
                Ok(ForwardOutcome::NotRunning)
            } else {
                Err(error)
            }
        }
    }
}

/// Read the instance record and forward an open request. A missing record or
/// a refused connection means no window is running.
pub fn send_open(
    instance_file: &Path,
    arg: &str,
    browser: Option<bool>,
    timeout: Duration,
) -> Result<ForwardOutcome, InstanceError> {
    let request = IpcRequest {
        action: "open".to_string(),
        arg: Some(arg.to_string()),
        window: None,
        browser,
    };
    send_request(instance_file, &request, timeout)
}

/// Read the instance record and ask the running shell to open a focus window
/// for `tool`. `window_id` becomes the optional `&win=<id>` part of the focus
/// address. A missing record or a refused connection means no shell is
/// running.
pub fn send_focus(
    instance_file: &Path,
    tool: &str,
    window_id: Option<&str>,
    browser: Option<bool>,
    timeout: Duration,
) -> Result<ForwardOutcome, InstanceError> {
    let request = IpcRequest {
        action: "focus".to_string(),
        arg: Some(tool.to_string()),
        window: window_id.map(|id| id.to_string()),
        browser,
    };
    send_request(instance_file, &request, timeout)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("formularly-instance-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn record_round_trip_and_owner_only_permissions() {
        let dir = temp_dir("record");
        let path = dir.join("desktop-instance.json");
        let record = InstanceRecord::new(9000, "http://127.0.0.1:9000/".into(), new_secret().unwrap(), "0.4.1.0".into());
        write_record(&path, &record).unwrap();
        let loaded = read_record(&path).unwrap().unwrap();
        assert_eq!(loaded, record);
        assert_eq!(loaded.service, SERVICE_NAME);
        assert_eq!(loaded.protocol, 1);
        assert!(loaded.secret.len() >= 40);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = fs::metadata(&path).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600);
        }
        assert!(read_record(&dir.join("missing.json")).unwrap().is_none());
        fs::write(&path, "{bad json").unwrap();
        assert!(read_record(&path).is_err());
        fs::write(&path, r#"{"version":1,"service":"other","protocol":1,"pid":1,"port":1,"url":"http://x","secret":"s","started":0,"appVersion":"0"}"#).unwrap();
        assert!(read_record(&path).unwrap_err().message.contains("another service"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn secrets_are_unique_and_url_safe() {
        let a = new_secret().unwrap();
        let b = new_secret().unwrap();
        assert_ne!(a, b);
        assert!(a.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_'));
        assert_eq!(base64::engine::general_purpose::URL_SAFE_NO_PAD.decode(a.as_bytes()).unwrap().len(), 32);
    }

    #[test]
    fn lock_is_exclusive_and_released_on_drop() {
        let dir = temp_dir("lock");
        let path = dir.join("desktop-instance.lock");
        let first = InstanceLock::try_acquire(&path).unwrap();
        assert!(first.is_some());
        let second = InstanceLock::try_acquire(&path).unwrap();
        assert!(second.is_none());
        let waited = InstanceLock::acquire_with_timeout(&path, Duration::from_millis(80), Duration::from_millis(10)).unwrap();
        assert!(waited.is_none());
        drop(first);
        // The lock is free once the holder is dropped. Another test of this
        // binary that starts a program at that moment shares the open file
        // with the child until it has started (macOS keeps the lock with the
        // open file), so allow a short wait instead of one immediate try.
        let third = InstanceLock::acquire_with_timeout(&path, Duration::from_secs(3), Duration::from_millis(10)).unwrap();
        assert!(third.is_some());
        drop(third);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn stale_records_are_cleaned_up() {
        let dir = temp_dir("stale");
        let instance_file = dir.join(settings::INSTANCE_FILE);
        let lock_file = dir.join(settings::INSTANCE_LOCK_FILE);
        let record = InstanceRecord::new(9000, "http://127.0.0.1:9000/".into(), new_secret().unwrap(), "0.4.1.0".into());
        write_record(&instance_file, &record).unwrap();
        assert!(cleanup_stale(&instance_file, &lock_file));
        assert!(!instance_file.exists());
        assert!(!cleanup_stale(&instance_file, &lock_file));

        write_record(&instance_file, &record).unwrap();
        let guard = InstanceLock::try_acquire(&lock_file).unwrap().unwrap();
        assert!(!cleanup_stale(&instance_file, &lock_file));
        assert!(instance_file.exists());
        drop(guard);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn ipc_server_forwards_open_requests_and_rejects_bad_secrets() {
        let seen: Arc<Mutex<Vec<IpcRequest>>> = Arc::new(Mutex::new(Vec::new()));
        let seen_handler = seen.clone();
        let secret = new_secret().unwrap();
        let server = IpcServer::start(secret.clone(), move |request| {
            seen_handler.lock().unwrap().push(request.clone());
            IpcResponse {
                ok: true,
                url: Some("http://127.0.0.1:8000/#open=fq1.a.b".into()),
                opened: Some("app".into()),
                error: None,
            }
        })
        .unwrap();
        let record = InstanceRecord::new(server.port(), "http://127.0.0.1:8000/".into(), secret, "0.4.1.0".into());
        let response = forward_request(
            &record,
            &IpcRequest { action: "open".into(), arg: Some("formularly://equation/eq_1".into()), window: None, browser: None },
            Duration::from_secs(2),
        )
        .unwrap();
        assert!(response.ok);
        assert_eq!(response.opened.as_deref(), Some("app"));
        assert_eq!(seen.lock().unwrap().len(), 1);
        assert_eq!(seen.lock().unwrap()[0].arg.as_deref(), Some("formularly://equation/eq_1"));

        let wrong = InstanceRecord { secret: "wrong-secret".into(), ..record.clone() };
        let response = forward_request(
            &wrong,
            &IpcRequest { action: "open".into(), arg: None, window: None, browser: None },
            Duration::from_secs(2),
        )
        .unwrap();
        assert!(!response.ok);
        assert_eq!(response.error.as_deref(), Some("Authentication failed"));
        assert_eq!(seen.lock().unwrap().len(), 1);
    }

    #[test]
    fn ipc_server_rejects_malformed_and_oversized_requests() {
        let secret = new_secret().unwrap();
        let server = IpcServer::start(secret.clone(), |_| IpcResponse::ok()).unwrap();
        let address = SocketAddr::from(([127, 0, 0, 1], server.port()));

        let mut stream = TcpStream::connect(address).unwrap();
        stream.write_all(b"not json\n").unwrap();
        let line = read_line_limited(&mut stream, 1024).unwrap().unwrap();
        let response: IpcResponse = serde_json::from_slice(&line).unwrap();
        assert!(!response.ok);
        assert_eq!(response.error.as_deref(), Some("Malformed request"));

        let mut stream = TcpStream::connect(address).unwrap();
        let huge = vec![b'a'; MAX_REQUEST_BYTES + 8192];
        stream.write_all(&huge).unwrap();
        let line = read_line_limited(&mut stream, MAX_REQUEST_BYTES * 2).unwrap().unwrap();
        let response: IpcResponse = serde_json::from_slice(&line).unwrap();
        assert!(!response.ok);
        assert_eq!(response.error.as_deref(), Some("Request is too large"));
    }

    #[test]
    fn send_open_reports_not_running_without_a_record_or_server() {
        let dir = temp_dir("send");
        let instance_file = dir.join(settings::INSTANCE_FILE);
        assert_eq!(
            send_open(&instance_file, "formularly://equation/eq_1", None, Duration::from_millis(300)).unwrap(),
            ForwardOutcome::NotRunning
        );
        let record = InstanceRecord::new(1, "http://127.0.0.1:1/".into(), new_secret().unwrap(), "0.4.1.0".into());
        write_record(&instance_file, &record).unwrap();
        let outcome = send_open(&instance_file, "formularly://equation/eq_1", None, Duration::from_millis(300)).unwrap();
        assert_eq!(outcome, ForwardOutcome::NotRunning);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn send_focus_forwards_the_tool_and_window_id() {
        let dir = temp_dir("send-focus");
        let instance_file = dir.join(settings::INSTANCE_FILE);
        let seen: Arc<Mutex<Vec<IpcRequest>>> = Arc::new(Mutex::new(Vec::new()));
        let seen_handler = seen.clone();
        let secret = new_secret().unwrap();
        let server = IpcServer::start(secret.clone(), move |request| {
            seen_handler.lock().unwrap().push(request.clone());
            IpcResponse {
                ok: true,
                url: Some("http://127.0.0.1:8000/?focus=calculator&win=w1".into()),
                opened: Some("app".into()),
                error: None,
            }
        })
        .unwrap();
        let record = InstanceRecord::new(
            server.port(),
            "http://127.0.0.1:8000/".into(),
            secret,
            formularly_core::PRODUCT_VERSION.into(),
        );
        write_record(&instance_file, &record).unwrap();
        let outcome = send_focus(&instance_file, "calculator", Some("w1"), None, Duration::from_secs(2)).unwrap();
        match outcome {
            ForwardOutcome::Forwarded(response) => {
                assert!(response.ok, "{response:?}");
                assert_eq!(response.opened.as_deref(), Some("app"));
                assert_eq!(response.url.as_deref(), Some("http://127.0.0.1:8000/?focus=calculator&win=w1"));
            }
            other => panic!("expected forwarded request, got {other:?}"),
        }
        let requests = seen.lock().unwrap().clone();
        assert_eq!(requests.len(), 1);
        assert_eq!(requests[0].action, "focus");
        assert_eq!(requests[0].arg.as_deref(), Some("calculator"));
        assert_eq!(requests[0].window.as_deref(), Some("w1"));

        let missing = dir.join("missing.json");
        assert_eq!(
            send_focus(&missing, "solve", None, None, Duration::from_millis(200)).unwrap(),
            ForwardOutcome::NotRunning
        );
        let dead = InstanceRecord::new(1, "http://127.0.0.1:1/".into(), new_secret().unwrap(), "0".into());
        write_record(&missing, &dead).unwrap();
        assert_eq!(
            send_focus(&missing, "solve", None, None, Duration::from_millis(200)).unwrap(),
            ForwardOutcome::NotRunning
        );
        let _ = fs::remove_dir_all(&dir);
    }
}
