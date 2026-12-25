//! Single-instance election, local IPC, pending opens and the replay guard.
//!
//! The first Formularly process for a user takes an exclusive lock file and
//! serves small JSON requests on a per-user endpoint (an abstract Unix socket
//! on Linux, a socket file on other Unix systems, a loopback TCP port on
//! Windows). A second process forwards its open request to the first one and
//! exits. Messages are framed with a 4-byte length plus an HMAC-SHA256 tag
//! keyed with a random per-launch secret, so only processes that can read the
//! instance record readable only by the current user can talk to the listener.

use crate::settings::{config_dir, runtime_dir};
use crate::util::{
    atomic_write, base64url_decode, base64url_encode, constant_time_eq, hmac_sha256, now_unix,
    random_bytes, sha256_hex,
};
use serde_json::{Map, Value};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

pub const SERVICE_NAME: &str = "formularly-open";
pub const PROTOCOL_VERSION: i64 = 1;
pub const DEFAULT_TIMEOUT: Duration = Duration::from_secs(3);
pub const MAX_REQUEST_BYTES: usize = 1_048_576;

// ---------------------------------------------------------------------------
// File locks
// ---------------------------------------------------------------------------

#[cfg(unix)]
mod lock_impl {
    use std::fs::{File, OpenOptions};
    use std::io;
    use std::os::unix::io::AsRawFd;
    use std::path::Path;

    extern "C" {
        fn flock(fd: i32, operation: i32) -> i32;
    }
    const LOCK_EX: i32 = 2;
    const LOCK_NB: i32 = 4;
    const LOCK_UN: i32 = 8;

    pub fn open(path: &Path) -> io::Result<File> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        OpenOptions::new().read(true).write(true).create(true).open(path)
    }

    pub fn try_lock(file: &File) -> bool {
        let rc = unsafe { flock(file.as_raw_fd(), LOCK_EX | LOCK_NB) };
        rc == 0
    }

    pub fn unlock(file: &File) {
        unsafe {
            flock(file.as_raw_fd(), LOCK_UN);
        }
    }

    /// Opening the lock file never fails because another process holds it.
    pub fn is_busy(_err: &io::Error) -> bool {
        false
    }
}

#[cfg(windows)]
mod lock_impl {
    use std::fs::{File, OpenOptions};
    use std::io;
    use std::os::windows::fs::OpenOptionsExt;
    use std::path::Path;

    // ERROR_SHARING_VIOLATION: the file is open without sharing.
    const ERROR_SHARING_VIOLATION: i32 = 32;

    pub fn open(path: &Path) -> io::Result<File> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        // share_mode(0) gives an exclusive handle held until the file is
        // closed; the system releases it when the process exits. A second
        // open fails with a sharing violation, which means the lock is held.
        OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .share_mode(0)
            .open(path)
    }

    pub fn try_lock(_file: &File) -> bool {
        true
    }

    pub fn unlock(_file: &File) {}

    pub fn is_busy(err: &io::Error) -> bool {
        err.raw_os_error() == Some(ERROR_SHARING_VIOLATION)
    }
}

#[cfg(not(any(unix, windows)))]
mod lock_impl {
    use std::fs::{File, OpenOptions};
    use std::io;
    use std::path::Path;

    pub fn open(path: &Path) -> io::Result<File> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        OpenOptions::new().read(true).write(true).create(true).open(path)
    }

    pub fn try_lock(_file: &File) -> bool {
        true
    }

    pub fn unlock(_file: &File) {}

    pub fn is_busy(_err: &io::Error) -> bool {
        false
    }
}

/// An advisory exclusive lock on a file. The operating system releases it
/// when the process exits, so a crash never blocks later starts.
pub struct FileLock {
    path: PathBuf,
    file: Option<std::fs::File>,
    locked: bool,
}

impl FileLock {
    /// Try to take the lock, polling until `timeout` elapses. Returns `None`
    /// when another process holds it.
    pub fn acquire(path: &Path, timeout: Duration) -> io::Result<Option<FileLock>> {
        if let Some(parent) = path.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        let deadline = Instant::now() + timeout;
        loop {
            match lock_impl::open(path) {
                Ok(file) => {
                    crate::util::restrict_permissions(path, 0o600);
                    if lock_impl::try_lock(&file) {
                        return Ok(Some(FileLock {
                            path: path.to_path_buf(),
                            file: Some(file),
                            locked: true,
                        }));
                    }
                }
                // On Windows another holder makes the exclusive open fail;
                // that is contention, not an error.
                Err(err) if lock_impl::is_busy(&err) => {}
                Err(err) => return Err(err),
            }
            if Instant::now() >= deadline {
                return Ok(None);
            }
            thread::sleep(Duration::from_millis(15));
        }
    }

    pub fn locked(&self) -> bool {
        self.locked
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn release(&mut self) {
        if let Some(file) = self.file.take() {
            if self.locked {
                lock_impl::unlock(&file);
            }
            self.locked = false;
        }
    }
}

impl Drop for FileLock {
    fn drop(&mut self) {
        self.release();
    }
}

// ---------------------------------------------------------------------------
// Per-user identity and paths
// ---------------------------------------------------------------------------

#[cfg(unix)]
fn current_uid() -> u32 {
    extern "C" {
        fn getuid() -> u32;
    }
    unsafe { getuid() }
}

#[cfg(not(unix))]
fn current_uid() -> u32 {
    0
}

fn os_name() -> &'static str {
    if cfg!(windows) {
        "nt"
    } else {
        "posix"
    }
}

/// Stable per-user, per-configuration-directory identifier for IPC files.
pub fn identity() -> String {
    let user = std::env::var("USER")
        .or_else(|_| std::env::var("USERNAME"))
        .unwrap_or_default();
    let seed = format!(
        "{}|{}|{}|{}",
        os_name(),
        config_dir(false).display(),
        user,
        current_uid()
    );
    sha256_hex(seed.as_bytes())[..12].to_string()
}

pub fn instance_path(ident: Option<&str>) -> PathBuf {
    let ident = ident.map(|s| s.to_string()).unwrap_or_else(identity);
    runtime_dir(true).join(format!("instance-{ident}.json"))
}

pub fn lock_path(ident: Option<&str>) -> PathBuf {
    let ident = ident.map(|s| s.to_string()).unwrap_or_else(identity);
    runtime_dir(true).join(format!("instance-{ident}.lock"))
}

pub fn pending_path(ident: Option<&str>) -> PathBuf {
    let ident = ident.map(|s| s.to_string()).unwrap_or_else(identity);
    runtime_dir(true).join(format!("pending-{ident}.json"))
}

/// Local endpoint address for the single-instance listener of `ident`.
///
/// Linux uses an abstract Unix socket so there is no stale socket file and no
/// 108-byte path limit; other Unix systems use a socket file in the runtime
/// directory; Windows has no Unix domain sockets in the standard library and
/// uses a loopback TCP port chosen at bind time (`127.0.0.1:0#label`).
#[cfg(target_os = "linux")]
pub fn endpoint_address(ident: &str) -> String {
    // Abstract socket: not a filesystem path, so no stale socket files and no
    // 108-byte path limit.
    format!("@{SERVICE_NAME}-{ident}")
}

#[cfg(all(unix, not(target_os = "linux")))]
pub fn endpoint_address(ident: &str) -> String {
    let runtime = runtime_dir(true);
    let path = runtime.join(format!("{SERVICE_NAME}-{ident}.sock"));
    if path.to_string_lossy().len() > 100 {
        let dir = std::env::temp_dir().join(format!("formularly-open-{}", current_uid()));
        let _ = std::fs::create_dir_all(&dir);
        return dir.join(format!("open-{ident}.sock")).to_string_lossy().into_owned();
    }
    path.to_string_lossy().into_owned()
}

#[cfg(not(unix))]
pub fn endpoint_address(ident: &str) -> String {
    // Windows has no Unix domain sockets in the standard library; use a
    // loopback endpoint recorded in the instance file instead.
    format!("127.0.0.1:0#{SERVICE_NAME}-{ident}")
}

/// Transport family stored in the instance record for [`endpoint_address`].
pub fn endpoint_family() -> &'static str {
    if cfg!(unix) {
        "AF_UNIX"
    } else {
        "TCP"
    }
}

// ---------------------------------------------------------------------------
// Instance record
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq)]
pub struct InstanceRecord {
    pub pid: u32,
    pub address: String,
    pub family: String,
    pub secret: Vec<u8>,
    pub started: f64,
    pub protocol: i64,
}

impl InstanceRecord {
    pub fn to_value(&self) -> Value {
        let mut map = Map::new();
        map.insert("version".into(), Value::from(1));
        map.insert("service".into(), Value::String(SERVICE_NAME.into()));
        map.insert("protocol".into(), Value::from(self.protocol));
        map.insert("pid".into(), Value::from(self.pid));
        map.insert("address".into(), Value::String(self.address.clone()));
        map.insert("family".into(), Value::String(self.family.clone()));
        map.insert("secret".into(), Value::String(base64url_encode(&self.secret)));
        map.insert("started".into(), Value::from(self.started));
        Value::Object(map)
    }

    pub fn from_value(value: &Value) -> Result<InstanceRecord, String> {
        let map = value
            .as_object()
            .ok_or_else(|| "Instance record is not an object".to_string())?;
        if map.get("service").and_then(|v| v.as_str()) != Some(SERVICE_NAME) {
            return Err("Instance record belongs to another service".into());
        }
        let pid = map
            .get("pid")
            .and_then(|v| v.as_u64())
            .ok_or_else(|| "Malformed instance record: missing pid".to_string())? as u32;
        let address = map
            .get("address")
            .and_then(|v| v.as_str())
            .ok_or_else(|| "Malformed instance record: missing address".to_string())?
            .to_string();
        let family = map
            .get("family")
            .and_then(|v| v.as_str())
            .ok_or_else(|| "Malformed instance record: missing family".to_string())?
            .to_string();
        let secret_text = map
            .get("secret")
            .and_then(|v| v.as_str())
            .ok_or_else(|| "Malformed instance record: missing secret".to_string())?;
        let secret = base64url_decode(secret_text)
            .map_err(|_| "Malformed instance record: secret is not base64url".to_string())?;
        if secret.len() != 32 {
            return Err("Instance record has an invalid secret".into());
        }
        if family != "AF_UNIX" && family != "AF_PIPE" && family != "TCP" {
            return Err("Instance record has an unsupported transport".into());
        }
        let started = map.get("started").and_then(|v| v.as_f64()).unwrap_or(0.0);
        let protocol = map
            .get("protocol")
            .and_then(|v| v.as_i64())
            .unwrap_or(PROTOCOL_VERSION);
        Ok(InstanceRecord {
            pid,
            address,
            family,
            secret,
            started,
            protocol,
        })
    }
}

pub fn read_instance(path: Option<&Path>) -> Result<Option<InstanceRecord>, String> {
    let target = match path {
        Some(p) => p.to_path_buf(),
        None => instance_path(None),
    };
    let raw = match std::fs::read_to_string(&target) {
        Ok(text) => text,
        Err(err) if err.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(err) => return Err(format!("Could not read instance record: {err}")),
    };
    let value: Value =
        serde_json::from_str(&raw).map_err(|err| format!("Instance record is not valid JSON: {err}"))?;
    InstanceRecord::from_value(&value).map(Some)
}

fn remove_quietly(path: &Path) {
    let _ = std::fs::remove_file(path);
}

/// Remove instance files left by a dead process. The lock decides whether
/// another process is still alive.
pub fn cleanup_stale(
    record: Option<&InstanceRecord>,
    instance_file: Option<&Path>,
    lock_file: Option<&Path>,
) -> bool {
    let target = instance_file
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| instance_path(None));
    let lock_target = lock_file
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| lock_path(None));
    let guard = match FileLock::acquire(&lock_target, Duration::ZERO) {
        Ok(Some(guard)) => guard,
        _ => return false,
    };
    let owned;
    let rec = match record {
        Some(r) => Some(r.clone()),
        None => {
            owned = read_instance(Some(&target)).ok().flatten();
            owned
        }
    };
    if let Some(rec) = &rec {
        if rec.family == "AF_UNIX" && !rec.address.starts_with('@') {
            remove_quietly(Path::new(&rec.address));
        }
    }
    remove_quietly(&target);
    drop(guard);
    true
}

// ---------------------------------------------------------------------------
// Framed transport
// ---------------------------------------------------------------------------

fn write_frame(stream: &mut impl Write, secret: &[u8], payload: &[u8]) -> io::Result<()> {
    let len = payload.len() as u32;
    stream.write_all(&len.to_be_bytes())?;
    stream.write_all(payload)?;
    let mac = hmac_sha256(secret, payload);
    stream.write_all(&mac)?;
    stream.flush()
}

fn read_frame(stream: &mut impl Read, secret: &[u8], limit: usize) -> io::Result<Vec<u8>> {
    let mut len_buf = [0u8; 4];
    stream.read_exact(&mut len_buf)?;
    let len = u32::from_be_bytes(len_buf) as usize;
    if len > limit {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "frame is too large"));
    }
    let mut payload = vec![0u8; len];
    stream.read_exact(&mut payload)?;
    let mut mac = [0u8; 32];
    stream.read_exact(&mut mac)?;
    let expected = hmac_sha256(secret, &payload);
    if !constant_time_eq(&expected, &mac) {
        return Err(io::Error::new(io::ErrorKind::PermissionDenied, "authentication failed"));
    }
    Ok(payload)
}

// ---------------------------------------------------------------------------
// Endpoint (Unix domain socket / loopback TCP on Windows)
// ---------------------------------------------------------------------------

#[cfg(unix)]
mod endpoint {
    use super::*;
    use std::os::unix::net::{UnixListener, UnixStream};

    pub enum Listener {
        Unix(UnixListener),
        Tcp(std::net::TcpListener),
    }

    pub enum Conn {
        Unix(UnixStream),
        Tcp(std::net::TcpStream),
    }

    impl Listener {
        pub fn bind(address: &str) -> io::Result<Listener> {
            if let Some(rest) = address.strip_prefix('@') {
                #[cfg(target_os = "linux")]
                {
                    use std::os::linux::net::SocketAddrExt;
                    let addr = std::os::unix::net::SocketAddr::from_abstract_name(rest.as_bytes())?;
                    let listener = UnixListener::bind_addr(&addr)?;
                    listener.set_nonblocking(true)?;
                    return Ok(Listener::Unix(listener));
                }
                #[cfg(not(target_os = "linux"))]
                {
                    let _ = rest;
                    return Err(io::Error::new(
                        io::ErrorKind::Unsupported,
                        "abstract sockets are only available on Linux",
                    ));
                }
            }
            if let Some(port) = address.strip_prefix("tcp:") {
                let listener = std::net::TcpListener::bind(port)?;
                listener.set_nonblocking(true)?;
                return Ok(Listener::Tcp(listener));
            }
            let path = std::path::Path::new(address);
            if let Some(parent) = path.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            remove_quietly(path);
            let listener = UnixListener::bind(path)?;
            crate::util::restrict_permissions(path, 0o600);
            listener.set_nonblocking(true)?;
            Ok(Listener::Unix(listener))
        }

        pub fn accept(&self) -> io::Result<Option<Conn>> {
            match self {
                Listener::Unix(listener) => match listener.accept() {
                    Ok((stream, _)) => {
                        stream.set_nonblocking(false)?;
                        Ok(Some(Conn::Unix(stream)))
                    }
                    Err(err) if err.kind() == io::ErrorKind::WouldBlock => Ok(None),
                    Err(err) => Err(err),
                },
                Listener::Tcp(listener) => match listener.accept() {
                    Ok((stream, _)) => {
                        stream.set_nonblocking(false)?;
                        Ok(Some(Conn::Tcp(stream)))
                    }
                    Err(err) if err.kind() == io::ErrorKind::WouldBlock => Ok(None),
                    Err(err) => Err(err),
                },
            }
        }

        pub fn local_address(&self) -> Option<String> {
            match self {
                Listener::Tcp(listener) => listener
                    .local_addr()
                    .ok()
                    .map(|addr| format!("tcp:{addr}")),
                _ => None,
            }
        }
    }

    pub fn connect(address: &str, timeout: Duration) -> io::Result<Conn> {
        if let Some(rest) = address.strip_prefix('@') {
            #[cfg(target_os = "linux")]
            {
                use std::os::linux::net::SocketAddrExt;
                let addr = std::os::unix::net::SocketAddr::from_abstract_name(rest.as_bytes())?;
                let stream = UnixStream::connect_addr(&addr)?;
                stream.set_read_timeout(Some(timeout))?;
                stream.set_write_timeout(Some(timeout))?;
                return Ok(Conn::Unix(stream));
            }
            #[cfg(not(target_os = "linux"))]
            {
                let _ = rest;
                return Err(io::Error::new(
                    io::ErrorKind::Unsupported,
                    "abstract sockets are only available on Linux",
                ));
            }
        }
        if let Some(target) = address.strip_prefix("tcp:") {
            let stream = std::net::TcpStream::connect_timeout(
                &target
                    .parse()
                    .map_err(|e| io::Error::new(io::ErrorKind::InvalidInput, format!("{e}")))?,
                timeout,
            )?;
            stream.set_read_timeout(Some(timeout))?;
            stream.set_write_timeout(Some(timeout))?;
            return Ok(Conn::Tcp(stream));
        }
        let stream = UnixStream::connect(address)?;
        stream.set_read_timeout(Some(timeout))?;
        stream.set_write_timeout(Some(timeout))?;
        Ok(Conn::Unix(stream))
    }

    impl Conn {
        pub fn send(&mut self, secret: &[u8], payload: &[u8]) -> io::Result<()> {
            match self {
                Conn::Unix(stream) => write_frame(stream, secret, payload),
                Conn::Tcp(stream) => write_frame(stream, secret, payload),
            }
        }

        pub fn recv(&mut self, secret: &[u8]) -> io::Result<Vec<u8>> {
            match self {
                Conn::Unix(stream) => read_frame(stream, secret, MAX_REQUEST_BYTES),
                Conn::Tcp(stream) => read_frame(stream, secret, MAX_REQUEST_BYTES),
            }
        }
    }
}

#[cfg(not(unix))]
mod endpoint {
    use super::*;
    use std::net::{TcpListener, TcpStream};

    pub enum Listener {
        Tcp(TcpListener),
    }

    pub enum Conn {
        Tcp(TcpStream),
    }

    impl Listener {
        pub fn bind(address: &str) -> io::Result<Listener> {
            let target = address.strip_prefix("tcp:").unwrap_or(address);
            let target = target
                .split('#')
                .next()
                .unwrap_or(target);
            let listener = TcpListener::bind(target)?;
            listener.set_nonblocking(true)?;
            Ok(Listener::Tcp(listener))
        }

        pub fn accept(&self) -> io::Result<Option<Conn>> {
            match self {
                Listener::Tcp(listener) => match listener.accept() {
                    Ok((stream, _)) => {
                        stream.set_nonblocking(false)?;
                        Ok(Some(Conn::Tcp(stream)))
                    }
                    Err(err) if err.kind() == io::ErrorKind::WouldBlock => Ok(None),
                    Err(err) => Err(err),
                },
            }
        }

        pub fn local_address(&self) -> Option<String> {
            match self {
                Listener::Tcp(listener) => listener
                    .local_addr()
                    .ok()
                    .map(|addr| format!("tcp:{addr}")),
            }
        }
    }

    pub fn connect(address: &str, timeout: Duration) -> io::Result<Conn> {
        let target = address.strip_prefix("tcp:").unwrap_or(address);
        let target = target.split('#').next().unwrap_or(target);
        let stream = TcpStream::connect_timeout(
            &target
                .parse()
                .map_err(|e| io::Error::new(io::ErrorKind::InvalidInput, format!("{e}")))?,
            timeout,
        )?;
        stream.set_read_timeout(Some(timeout))?;
        stream.set_write_timeout(Some(timeout))?;
        Ok(Conn::Tcp(stream))
    }

    impl Conn {
        pub fn send(&mut self, secret: &[u8], payload: &[u8]) -> io::Result<()> {
            match self {
                Conn::Tcp(stream) => write_frame(stream, secret, payload),
            }
        }

        pub fn recv(&mut self, secret: &[u8]) -> io::Result<Vec<u8>> {
            match self {
                Conn::Tcp(stream) => read_frame(stream, secret, MAX_REQUEST_BYTES),
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Instance server and client
// ---------------------------------------------------------------------------

pub type InstanceHandler = Box<dyn Fn(&Value) -> Value + Send + Sync>;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum InstanceError {
    AlreadyRunning,
    Timeout,
    Failed(String),
}

impl std::fmt::Display for InstanceError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            InstanceError::AlreadyRunning => {
                f.write_str("Another Formularly instance holds the single-instance lock")
            }
            InstanceError::Timeout => {
                f.write_str("The running Formularly instance did not answer in time")
            }
            InstanceError::Failed(message) => f.write_str(message),
        }
    }
}

impl std::error::Error for InstanceError {}

/// Owns the single-instance lock and serves JSON requests until stopped.
pub struct InstanceServer {
    handler: Arc<InstanceHandler>,
    address: String,
    family: String,
    instance_file: PathBuf,
    lock_file: PathBuf,
    secret: Vec<u8>,
    started_at: f64,
    running: Arc<AtomicBool>,
    lock: Mutex<Option<FileLock>>,
    thread: Mutex<Option<JoinHandle<()>>>,
    handled: Arc<std::sync::atomic::AtomicU64>,
}

impl InstanceServer {
    pub fn new(handler: InstanceHandler) -> Self {
        let ident = identity();
        Self::with_paths(
            handler,
            &endpoint_address(&ident),
            endpoint_family(),
            instance_path(Some(&ident)),
            lock_path(Some(&ident)),
        )
    }

    pub fn with_paths(
        handler: InstanceHandler,
        address: &str,
        family: &str,
        instance_file: PathBuf,
        lock_file: PathBuf,
    ) -> Self {
        Self {
            handler: Arc::new(handler),
            address: address.to_string(),
            family: family.to_string(),
            instance_file,
            lock_file,
            secret: random_bytes(32),
            started_at: 0.0,
            running: Arc::new(AtomicBool::new(false)),
            lock: Mutex::new(None),
            thread: Mutex::new(None),
            handled: Arc::new(std::sync::atomic::AtomicU64::new(0)),
        }
    }

    pub fn record(&self) -> InstanceRecord {
        InstanceRecord {
            pid: std::process::id(),
            address: self.address.clone(),
            family: self.family.clone(),
            secret: self.secret.clone(),
            started: self.started_at,
            protocol: PROTOCOL_VERSION,
        }
    }

    pub fn requests_handled(&self) -> u64 {
        self.handled.load(Ordering::SeqCst)
    }

    pub fn address(&self) -> &str {
        &self.address
    }

    pub fn start(&self) -> Result<(), InstanceError> {
        if self.running.load(Ordering::SeqCst) {
            return Ok(());
        }
        let lock = FileLock::acquire(&self.lock_file, Duration::ZERO)
            .map_err(|err| InstanceError::Failed(format!("Could not open single-instance lock: {err}")))?;
        let lock = match lock {
            Some(lock) => lock,
            None => return Err(InstanceError::AlreadyRunning),
        };
        *self.lock.lock().unwrap() = Some(lock);
        let listener = match endpoint::Listener::bind(&self.address) {
            Ok(listener) => listener,
            Err(err) => {
                if let Some(mut guard) = self.lock.lock().unwrap().take() {
                    guard.release();
                }
                return Err(InstanceError::Failed(format!(
                    "Could not listen on {}: {err}",
                    self.address
                )));
            }
        };
        let address = listener
            .local_address()
            .unwrap_or_else(|| self.address.clone());
        // Persist the effective address (a TCP endpoint learns its port on bind).
        let mut record = self.record();
        record.address = address.clone();
        let mut text = serde_json::to_string_pretty(&record.to_value()).unwrap_or_default();
        text.push('\n');
        if let Err(err) = atomic_write(&self.instance_file, text.as_bytes(), 0o600) {
            return Err(InstanceError::Failed(format!(
                "Could not write instance record: {err}"
            )));
        }
        let started_at = now_unix();
        // Update the record written to disk with the real start time.
        let mut record = self.record();
        record.address = address.clone();
        record.started = started_at;
        let mut text = serde_json::to_string_pretty(&record.to_value()).unwrap_or_default();
        text.push('\n');
        let _ = atomic_write(&self.instance_file, text.as_bytes(), 0o600);
        let running = Arc::clone(&self.running);
        running.store(true, Ordering::SeqCst);
        let handler = Arc::clone(&self.handler);
        let secret = self.secret.clone();
        let handled = Arc::clone(&self.handled);
        let instance_file = self.instance_file.clone();
        let record_for_thread = record.clone();
        let join = thread::spawn(move || {
            while running.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok(Some(mut conn)) => {
                        let handler = Arc::clone(&handler);
                        let secret = secret.clone();
                        let handled = Arc::clone(&handled);
                        thread::spawn(move || {
                            let response = match conn.recv(&secret) {
                                Ok(payload) => {
                                    handled.fetch_add(1, Ordering::SeqCst);
                                    match serde_json::from_slice::<Value>(&payload) {
                                        Ok(request) => dispatch_request(&handler, &request),
                                        Err(_) => error_response("bad_request", "Request is not valid JSON"),
                                    }
                                }
                                Err(_) => return,
                            };
                            let bytes = serde_json::to_vec(&response).unwrap_or_default();
                            let _ = conn.send(&secret, &bytes);
                        });
                    }
                    Ok(None) => thread::sleep(Duration::from_millis(5)),
                    Err(_) => thread::sleep(Duration::from_millis(20)),
                }
            }
            // Remove the instance file only when it still describes us.
            if let Ok(Some(current)) = read_instance(Some(&instance_file)) {
                if current.pid == record_for_thread.pid && (current.started - record_for_thread.started).abs() < 1e-6 {
                    remove_quietly(&instance_file);
                }
            }
        });
        *self.thread.lock().unwrap() = Some(join);
        Ok(())
    }

    pub fn stop(&self) {
        self.running.store(false, Ordering::SeqCst);
        if let Some(join) = self.thread.lock().unwrap().take() {
            let _ = join.join();
        }
        if self.family == "AF_UNIX" && !self.address.starts_with('@') && !self.address.starts_with("tcp:") {
            remove_quietly(Path::new(&self.address));
        }
        if let Some(mut guard) = self.lock.lock().unwrap().take() {
            guard.release();
        }
    }
}

impl Drop for InstanceServer {
    fn drop(&mut self) {
        self.stop();
    }
}

fn error_response(code: &str, message: &str) -> Value {
    serde_json::json!({"ok": false, "code": code, "error": message})
}

fn dispatch_request(handler: &InstanceHandler, request: &Value) -> Value {
    let map = match request.as_object() {
        Some(map) => map,
        None => return error_response("bad_request", "Request must be a JSON object"),
    };
    match map.get("action").and_then(|v| v.as_str()) {
        Some(action) if !action.is_empty() => {}
        _ => return error_response("bad_request", "Request is missing an action"),
    }
    let mut response = handler(request);
    if let Some(obj) = response.as_object_mut() {
        obj.entry("ok").or_insert(Value::Bool(true));
        obj.entry("pid").or_insert(Value::from(std::process::id()));
    } else {
        return error_response("handler_error", "Handler returned a non-object response");
    }
    response
}

/// Send one request to the running instance. Returns `Ok(None)` when no
/// instance is reachable; `Err(InstanceError::Timeout)` when connected but the
/// answer did not arrive in time.
pub fn send_to_instance(
    payload: &Value,
    timeout: Duration,
    instance_file: Option<&Path>,
    lock_file: Option<&Path>,
) -> Result<Option<Value>, InstanceError> {
    let encoded = serde_json::to_vec(payload).map_err(|err| InstanceError::Failed(err.to_string()))?;
    if encoded.len() > MAX_REQUEST_BYTES {
        return Err(InstanceError::Failed("Request is too large".into()));
    }
    let target = instance_file
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| instance_path(None));
    let record = match read_instance(Some(&target)) {
        Ok(Some(record)) => record,
        Ok(None) => return Ok(None),
        Err(_) => {
            cleanup_stale(None, Some(&target), lock_file);
            return Ok(None);
        }
    };
    let mut conn = match endpoint::connect(&record.address, timeout) {
        Ok(conn) => conn,
        Err(_) => {
            cleanup_stale(Some(&record), Some(&target), lock_file);
            return Ok(None);
        }
    };
    conn.send(&record.secret, &encoded).map_err(|_| InstanceError::Failed("Could not send request".into()))?;
    match conn.recv(&record.secret) {
        Ok(bytes) => {
            let value: Value = serde_json::from_slice(&bytes)
                .map_err(|_| InstanceError::Failed("Instance returned invalid JSON".into()))?;
            if !value.is_object() {
                return Err(InstanceError::Failed("Instance returned a non-object response".into()));
            }
            Ok(Some(value))
        }
        Err(err)
            if err.kind() == io::ErrorKind::WouldBlock || err.kind() == io::ErrorKind::TimedOut =>
        {
            Err(InstanceError::Timeout)
        }
        Err(_) => Ok(None),
    }
}

// ---------------------------------------------------------------------------
// Pending opens store
// ---------------------------------------------------------------------------

/// File-backed queue for opens that arrived while the application was closed.
pub struct PendingStore {
    pub path: PathBuf,
    pub lock_path: PathBuf,
}

impl PendingStore {
    pub fn new(path: Option<PathBuf>) -> Self {
        let path = path.unwrap_or_else(|| pending_path(None));
        let lock_path = PathBuf::from(format!("{}.lock", path.display()));
        Self { path, lock_path }
    }

    fn read(&self) -> Result<Vec<Value>, InstanceError> {
        let raw = match std::fs::read_to_string(&self.path) {
            Ok(text) => text,
            Err(err) if err.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
            Err(err) => {
                return Err(InstanceError::Failed(format!(
                    "Could not read pending opens: {err}"
                )))
            }
        };
        let value: Value = serde_json::from_str(&raw)
            .map_err(|err| InstanceError::Failed(format!("Pending opens file is not valid JSON: {err}")))?;
        match value {
            Value::Array(items) => Ok(items.into_iter().filter(|item| item.is_object()).collect()),
            _ => Err(InstanceError::Failed(
                "Pending opens file must contain a JSON array".into(),
            )),
        }
    }

    fn write(&self, entries: &[Value]) -> Result<(), InstanceError> {
        let mut text = serde_json::to_string_pretty(&Value::Array(entries.to_vec()))
            .map_err(|err| InstanceError::Failed(err.to_string()))?;
        text.push('\n');
        atomic_write(&self.path, text.as_bytes(), 0o600)
            .map_err(|err| InstanceError::Failed(format!("Could not write pending opens: {err}")))
    }

    fn prune(entries: Vec<Value>, now: f64) -> Vec<Value> {
        entries
            .into_iter()
            .filter(|entry| match entry.get("expiresAt").and_then(|v| v.as_f64()) {
                Some(exp) => exp >= now - 60.0,
                None => true,
            })
            .collect()
    }

    fn with_lock<T>(&self, f: impl FnOnce(&Self) -> Result<T, InstanceError>) -> Result<T, InstanceError> {
        let guard = FileLock::acquire(&self.lock_path, Duration::from_secs(2))
            .map_err(|err| InstanceError::Failed(format!("Could not lock pending opens: {err}")))?
            .ok_or_else(|| InstanceError::Failed("Pending opens file is busy".into()))?;
        let result = f(self);
        drop(guard);
        result
    }

    pub fn list(&self) -> Result<Vec<Value>, InstanceError> {
        Ok(Self::prune(self.read()?, now_unix()))
    }

    pub fn append(&self, entry: &Value) -> Result<Value, InstanceError> {
        if !entry.is_object() {
            return Err(InstanceError::Failed("Pending entry must be an object".into()));
        }
        let mut record = entry.clone();
        if let Some(map) = record.as_object_mut() {
            map.entry("createdAt".to_string()).or_insert_with(|| Value::from(now_unix()));
        }
        self.with_lock(|store| {
            let mut entries = Self::prune(store.read()?, now_unix());
            entries.push(record.clone());
            store.write(&entries)?;
            Ok(record.clone())
        })
    }

    pub fn take(&self) -> Result<Vec<Value>, InstanceError> {
        self.with_lock(|store| {
            let entries = Self::prune(store.read()?, now_unix());
            store.write(&[])?;
            Ok(entries)
        })
    }

    pub fn pop_token(&self, token: &str) -> Result<Option<Value>, InstanceError> {
        self.with_lock(|store| {
            let entries = Self::prune(store.read()?, now_unix());
            let mut found = None;
            let mut kept = Vec::new();
            for entry in entries {
                if found.is_none() && entry.get("token").and_then(|v| v.as_str()) == Some(token) {
                    found = Some(entry);
                } else {
                    kept.push(entry);
                }
            }
            if found.is_some() {
                store.write(&kept)?;
            }
            Ok(found)
        })
    }

    pub fn remove_token(&self, token: &str) -> Result<bool, InstanceError> {
        Ok(self.pop_token(token)?.is_some())
    }

    pub fn clear(&self) -> Result<usize, InstanceError> {
        self.with_lock(|store| {
            let entries = store.read()?;
            store.write(&[])?;
            Ok(entries.len())
        })
    }
}

// ---------------------------------------------------------------------------
// Replay guard
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ReplayError {
    Busy,
    Unavailable(String),
}

impl std::fmt::Display for ReplayError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ReplayError::Busy => f.write_str("Replay guard is busy; try again"),
            ReplayError::Unavailable(message) => f.write_str(message),
        }
    }
}

/// Remembers consumed token nonces until their tokens would have expired.
pub struct ReplayGuard {
    pub path: PathBuf,
    pub lock_path: PathBuf,
}

impl ReplayGuard {
    pub fn new(path: Option<PathBuf>) -> Self {
        let base = runtime_dir(true);
        let path = path.unwrap_or_else(|| base.join(format!("consumed-{}.json", identity())));
        let lock_path = PathBuf::from(format!("{}.lock", path.display()));
        Self { path, lock_path }
    }

    fn read(&self) -> Result<Vec<(String, f64)>, ReplayError> {
        let raw = match std::fs::read_to_string(&self.path) {
            Ok(text) => text,
            Err(err) if err.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
            Err(err) => {
                return Err(ReplayError::Unavailable(format!(
                    "Could not read replay guard: {err}"
                )))
            }
        };
        let value: Value = serde_json::from_str(&raw)
            .map_err(|_| ReplayError::Unavailable("Replay guard file is not valid JSON".into()))?;
        let map = value
            .as_object()
            .ok_or_else(|| ReplayError::Unavailable("Replay guard file is not a JSON object".into()))?;
        let mut out = Vec::new();
        for (key, val) in map {
            if let Some(exp) = val.as_f64() {
                out.push((key.clone(), exp));
            }
        }
        Ok(out)
    }

    fn write(&self, entries: &[(String, f64)]) -> Result<(), ReplayError> {
        let mut map = Map::new();
        for (key, exp) in entries {
            map.insert(key.clone(), Value::from(*exp));
        }
        let mut text = serde_json::to_string(&Value::Object(map))
            .map_err(|err| ReplayError::Unavailable(err.to_string()))?;
        text.push('\n');
        atomic_write(&self.path, text.as_bytes(), 0o600)
            .map_err(|err| ReplayError::Unavailable(format!("Could not write replay guard: {err}")))
    }

    fn prune(entries: Vec<(String, f64)>, now: f64) -> Vec<(String, f64)> {
        let cutoff = now - 60.0;
        entries.into_iter().filter(|(_, exp)| *exp >= cutoff).collect()
    }

    pub fn is_consumed(&self, nonce: &str) -> Result<bool, ReplayError> {
        Ok(Self::prune(self.read()?, now_unix())
            .iter()
            .any(|(key, _)| key == nonce))
    }

    /// Return `true` the first time `nonce` is seen, `false` on a replay.
    pub fn check_and_mark(
        &self,
        nonce: &str,
        expires_at: Option<i64>,
        now: Option<f64>,
    ) -> Result<bool, ReplayError> {
        let current = now.unwrap_or_else(now_unix);
        let guard = FileLock::acquire(&self.lock_path, Duration::from_secs(2))
            .map_err(|_| ReplayError::Unavailable("Could not lock replay guard".into()))?
            .ok_or(ReplayError::Busy)?;
        let result = (|| -> Result<bool, ReplayError> {
            let mut entries = Self::prune(self.read()?, current);
            if entries.iter().any(|(key, _)| key == nonce) {
                return Ok(false);
            }
            let expiry = expires_at.map(|e| e as f64).unwrap_or(current + 86_400.0);
            entries.push((nonce.to_string(), expiry));
            self.write(&entries)?;
            Ok(true)
        })();
        drop(guard);
        result
    }
}

// ---------------------------------------------------------------------------
// Port probe
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PortStatus {
    Free,
    InUse,
    Unknown(String),
}

#[derive(Debug, Clone)]
pub struct PortCheck {
    pub status: PortStatus,
    pub elapsed_ms: f64,
}

/// Check whether `host:port` can be bound. Binding is attempted first because
/// it fails immediately; a short connection probe only runs when the bind
/// error is ambiguous, so an occupied port is reported without the long
/// timeouts a bare connect can hit on other systems.
pub fn check_port(host: &str, port: u16, timeout: Duration) -> PortCheck {
    let started = Instant::now();
    let status = match std::net::TcpListener::bind((host, port)) {
        Ok(_listener) => PortStatus::Free,
        Err(err) if err.kind() == io::ErrorKind::AddrInUse => PortStatus::InUse,
        Err(err) if err.kind() == io::ErrorKind::PermissionDenied => {
            // Privileged ports need elevation; a connection probe tells
            // whether something already listens there.
            let addr = format!("{host}:{port}");
            match addr.parse() {
                Ok(sock) => match std::net::TcpStream::connect_timeout(&sock, timeout) {
                    Ok(_) => PortStatus::InUse,
                    Err(connect_err) if connect_err.kind() == io::ErrorKind::ConnectionRefused => {
                        PortStatus::Unknown(format!("cannot bind: {err}"))
                    }
                    Err(_) => PortStatus::Unknown(format!("cannot bind: {err}")),
                },
                Err(_) => PortStatus::Unknown(format!("cannot bind: {err}")),
            }
        }
        Err(err) => PortStatus::Unknown(err.to_string()),
    };
    PortCheck {
        status,
        elapsed_ms: started.elapsed().as_secs_f64() * 1000.0,
    }
}

/// True when nothing is listening on `host:port`.
pub fn port_is_free(host: &str, port: u16) -> bool {
    check_port(host, port, Duration::from_millis(200)).status == PortStatus::Free
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lock_is_exclusive_and_released_on_drop() {
        let dir = std::env::temp_dir().join(format!("formularly-lock-{}", crate::util::random_hex_id(6)));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("instance.lock");
        let first = FileLock::acquire(&path, Duration::ZERO).unwrap().unwrap();
        assert!(first.locked());
        assert!(FileLock::acquire(&path, Duration::ZERO).unwrap().is_none());
        drop(first);
        let again = FileLock::acquire(&path, Duration::ZERO).unwrap();
        assert!(again.is_some());
        drop(again);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn pending_store_round_trip() {
        let dir = std::env::temp_dir().join(format!("formularly-pending-{}", crate::util::random_hex_id(6)));
        std::fs::create_dir_all(&dir).unwrap();
        let store = PendingStore::new(Some(dir.join("pending.json")));
        store
            .append(&serde_json::json!({"token": "fq1.a.b", "equationId": "eq_1", "expiresAt": 9_999_999_999i64}))
            .unwrap();
        store
            .append(&serde_json::json!({"token": "fq1.c.d", "equationId": "eq_2", "expiresAt": 9_999_999_999i64}))
            .unwrap();
        assert_eq!(store.list().unwrap().len(), 2);
        let popped = store.pop_token("fq1.a.b").unwrap().unwrap();
        assert_eq!(popped["equationId"], "eq_1");
        assert!(store.remove_token("fq1.missing").unwrap() == false);
        let taken = store.take().unwrap();
        assert_eq!(taken.len(), 1);
        assert!(store.list().unwrap().is_empty());
        store
            .append(&serde_json::json!({"token": "fq1.e.f", "expiresAt": 9_999_999_999i64}))
            .unwrap();
        assert_eq!(store.clear().unwrap(), 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn pending_store_prunes_expired_entries() {
        let dir = std::env::temp_dir().join(format!("formularly-pending-{}", crate::util::random_hex_id(6)));
        std::fs::create_dir_all(&dir).unwrap();
        let store = PendingStore::new(Some(dir.join("pending.json")));
        store
            .append(&serde_json::json!({"token": "old", "expiresAt": 1.0}))
            .unwrap();
        store
            .append(&serde_json::json!({"token": "new", "expiresAt": 9_999_999_999i64}))
            .unwrap();
        let listed = store.list().unwrap();
        assert_eq!(listed.len(), 1);
        assert_eq!(listed[0]["token"], "new");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn replay_guard_marks_first_use_only() {
        let dir = std::env::temp_dir().join(format!("formularly-replay-{}", crate::util::random_hex_id(6)));
        std::fs::create_dir_all(&dir).unwrap();
        let guard = ReplayGuard::new(Some(dir.join("consumed.json")));
        assert!(!guard.is_consumed("nonce1").unwrap());
        assert!(guard.check_and_mark("nonce1", Some(9_999_999_999), Some(1000.0)).unwrap());
        assert!(!guard.check_and_mark("nonce1", Some(9_999_999_999), Some(1001.0)).unwrap());
        assert!(guard.is_consumed("nonce1").unwrap());
        assert!(guard.check_and_mark("nonce2", Some(1000), Some(1002.0)).unwrap());
        // Expired entries are pruned once past their expiry plus a minute.
        let guard2 = ReplayGuard::new(Some(dir.join("consumed.json")));
        assert!(guard2.check_and_mark("nonce2", Some(1000), Some(5000.0)).unwrap());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn port_probe_detects_a_bound_port_quickly() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let check = check_port("127.0.0.1", port, Duration::from_millis(200));
        assert_eq!(check.status, PortStatus::InUse);
        assert!(check.elapsed_ms < 1000.0, "probe took {:.1} ms", check.elapsed_ms);
        drop(listener);
        let free = check_port("127.0.0.1", port, Duration::from_millis(200));
        assert_eq!(free.status, PortStatus::Free);
    }

    #[test]
    fn endpoint_addresses_match_the_platform_transport() {
        let ident = "test0123456789";
        let address = endpoint_address(ident);
        if cfg!(target_os = "linux") {
            assert_eq!(address, "@formularly-open-test0123456789");
            assert_eq!(endpoint_family(), "AF_UNIX");
        } else if cfg!(unix) {
            assert!(address.ends_with(".sock"), "{address}");
            assert!(address.contains(ident), "{address}");
            assert_eq!(endpoint_family(), "AF_UNIX");
        } else {
            // Windows binds a loopback port chosen at bind time.
            assert!(address.starts_with("127.0.0.1:0#"), "{address}");
            assert!(address.ends_with("formularly-open-test0123456789"), "{address}");
            assert_eq!(endpoint_family(), "TCP");
        }
    }

    #[test]
    fn instance_server_round_trip_and_single_instance() {
        let dir = std::env::temp_dir().join(format!("formularly-inst-{}", crate::util::random_hex_id(6)));
        std::fs::create_dir_all(&dir).unwrap();
        let ident = format!("test{}", crate::util::random_hex_id(4));
        let address = endpoint_address(&ident);
        let family = endpoint_family();
        let instance_file = dir.join("instance.json");
        let lock_file = dir.join("instance.lock");
        let handler: InstanceHandler = Box::new(|request: &Value| match request["action"].as_str() {
            Some("ping") => serde_json::json!({"ok": true, "service": "formularly-open"}),
            Some("echo") => serde_json::json!({"ok": true, "echo": request.get("value").cloned().unwrap_or(Value::Null)}),
            _ => serde_json::json!({"ok": false, "code": "unknown_action", "error": "Unknown action"}),
        });
        let server = InstanceServer::with_paths(
            handler,
            &address,
            family,
            instance_file.clone(),
            lock_file.clone(),
        );
        server.start().unwrap();
        let record = read_instance(Some(&instance_file)).unwrap().unwrap();
        assert_eq!(record.pid, std::process::id());
        assert_eq!(record.family, family);
        assert_eq!(record.secret.len(), 32);
        if family == "TCP" {
            assert!(record.address.starts_with("tcp:127.0.0.1:"), "{}", record.address);
        }

        let ping = send_to_instance(
            &serde_json::json!({"action": "ping"}),
            Duration::from_secs(2),
            Some(&instance_file),
            Some(&lock_file),
        )
        .unwrap()
        .unwrap();
        assert_eq!(ping["ok"], true);
        assert_eq!(ping["service"], "formularly-open");
        assert_eq!(ping["pid"], std::process::id());

        let echo = send_to_instance(
            &serde_json::json!({"action": "echo", "value": [1, 2, 3]}),
            Duration::from_secs(2),
            Some(&instance_file),
            Some(&lock_file),
        )
        .unwrap()
        .unwrap();
        assert_eq!(echo["echo"], serde_json::json!([1, 2, 3]));

        let bad = send_to_instance(
            &serde_json::json!({"action": "nope"}),
            Duration::from_secs(2),
            Some(&instance_file),
            Some(&lock_file),
        )
        .unwrap()
        .unwrap();
        assert_eq!(bad["ok"], false);
        assert_eq!(bad["code"], "unknown_action");

        // A second server on the same lock is rejected.
        let second = InstanceServer::with_paths(
            Box::new(|_: &Value| serde_json::json!({"ok": true})),
            &address,
            family,
            instance_file.clone(),
            lock_file.clone(),
        );
        assert_eq!(second.start().unwrap_err(), InstanceError::AlreadyRunning);
        assert!(server.requests_handled() >= 3);
        server.stop();
        assert!(read_instance(Some(&instance_file)).unwrap().is_none());
        // After stopping there is no instance to talk to.
        assert!(send_to_instance(
            &serde_json::json!({"action": "ping"}),
            Duration::from_millis(300),
            Some(&instance_file),
            Some(&lock_file),
        )
        .unwrap()
        .is_none());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn instance_record_validation() {
        let record = InstanceRecord {
            pid: 42,
            address: "@formularly-open-abc".into(),
            family: "AF_UNIX".into(),
            secret: vec![1u8; 32],
            started: 12.5,
            protocol: 1,
        };
        let value = record.to_value();
        assert_eq!(InstanceRecord::from_value(&value).unwrap(), record);
        let mut wrong = value.clone();
        wrong["service"] = Value::String("other".into());
        assert!(InstanceRecord::from_value(&wrong).is_err());
        let mut bad_secret = value;
        bad_secret["secret"] = Value::String("c2hvcnQ".into());
        assert!(InstanceRecord::from_value(&bad_secret).is_err());
    }
}
