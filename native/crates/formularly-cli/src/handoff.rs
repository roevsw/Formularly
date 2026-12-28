//! Authenticated local handoff API (`/api/handoff/*`) for the local server.
//!
//! Routes:
//!
//! * `GET  /api/handoff/ping` - liveness, pending requests and connected windows.
//! * `GET  /api/handoff/events?client=<id>` - server-sent events (`hello`, `open`).
//! * `GET  /api/handoff/activity` - snapshot of pending requests and connected windows.
//! * `POST /api/handoff/activity` - mark a window as the most recently active.
//! * `GET  /api/handoff/session` - the bearer token for same-origin pages.
//! * `POST /api/handoff/open` - validate and queue an open request (bearer token).
//! * `GET  /api/handoff/requests/<id>/document` - the queued document text and metadata.
//! * `POST /api/handoff/requests/<id>/ack` - release a queued request after loading.

use crate::http::{parse_query, percent_decode, HttpRequest};
use crate::paths;
use formularly_core::PRODUCT_VERSION;
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const HANDOFF_API_PREFIX: &str = "/api/handoff/";
pub const PROTOCOL: &str = "formularly";
pub const OPEN_MODES: [&str; 2] = ["panel", "window"];
pub const DEFAULT_OPEN_MODE: &str = "panel";
pub const ALLOWED_EXTENSIONS: [&str; 8] = [".eqe", ".fqeq", ".json", ".tex", ".latex", ".txt", ".mml", ".xml"];
pub const MAX_DOCUMENT_BYTES: u64 = 5 * 1024 * 1024;
pub const MAX_REQUEST_BYTES: usize = 64 * 1024;
pub const MAX_PENDING_REQUESTS: usize = 32;
pub const MAX_PENDING_BYTES: u64 = 32 * 1024 * 1024;
pub const REQUEST_TTL_SECONDS: f64 = 600.0;
pub const REPLAY_TTL_SECONDS: f64 = 900.0;
pub const CLOCK_SKEW_SECONDS: f64 = 300.0;
pub const SSE_KEEPALIVE_SECONDS: f64 = 15.0;

const LOOPBACK_HOSTS: [&str; 3] = ["127.0.0.1", "localhost", "::1"];
const TOKEN_QUERY_KEYS: [&str; 4] = ["token", "access_token", "api_key", "key"];
const BODY_FIELDS: [&str; 6] = ["request_id", "path", "mode", "title", "origin", "issued_at"];

static SUBSCRIBER_COUNTER: AtomicU64 = AtomicU64::new(0);

/// An error with a stable code, a human-readable message and an HTTP status.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HandoffError {
    pub code: String,
    pub message: String,
    pub status: u16,
}

impl HandoffError {
    pub fn new(code: &str, message: impl Into<String>, status: u16) -> Self {
        Self {
            code: code.to_string(),
            message: message.into(),
            status,
        }
    }

    fn bad(code: &str, message: impl Into<String>) -> Self {
        Self::new(code, message, 400)
    }
}

impl std::fmt::Display for HandoffError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for HandoffError {}

fn now_epoch() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs_f64())
        .unwrap_or(0.0)
}

fn random_hex(bytes: usize) -> String {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let counter = SUBSCRIBER_COUNTER.fetch_add(1, Ordering::SeqCst);
    let seed = format!("{}:{}:{}:{}", now.as_nanos(), std::process::id(), counter, bytes);
    let digest = crate::payload::sha256_hex(seed.as_bytes());
    digest[..(bytes * 2).min(digest.len())].to_string()
}

fn constant_time_eq(left: &[u8], right: &[u8]) -> bool {
    if left.len() != right.len() {
        return false;
    }
    let mut diff = 0u8;
    for (a, b) in left.iter().zip(right.iter()) {
        diff |= a ^ b;
    }
    diff == 0
}

fn is_lower_hex_id(text: &str) -> bool {
    text.len() == 32 && text.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn is_valid_origin_tag(text: &str) -> bool {
    !text.is_empty()
        && text.len() <= 40
        && text
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
}

fn clean_text(
    value: &Value,
    limit: usize,
    field: &str,
    pattern: Option<fn(&str) -> bool>,
) -> Result<String, HandoffError> {
    let text = match value {
        Value::String(s) => s.trim().to_string(),
        _ => return Err(HandoffError::bad("invalid_parameter", format!("{field} must be text"))),
    };
    if text.chars().count() > limit {
        return Err(HandoffError::bad(
            "invalid_parameter",
            format!("{field} is longer than {limit} characters"),
        ));
    }
    if text.chars().any(|c| (c as u32) < 0x20 || c as u32 == 0x7f) {
        return Err(HandoffError::bad(
            "invalid_parameter",
            format!("{field} contains control characters"),
        ));
    }
    if let Some(check) = pattern {
        if !check(&text) {
            return Err(HandoffError::bad(
                "invalid_parameter",
                format!("{field} has an unsupported format"),
            ));
        }
    }
    Ok(text)
}

// ---------------------------------------------------------------------------
// Document validation
// ---------------------------------------------------------------------------

fn is_within(path: &Path, parent: &Path) -> bool {
    match (path.canonicalize(), parent.canonicalize()) {
        (Ok(child), Ok(base)) => child.starts_with(base),
        _ => path.starts_with(parent),
    }
}

fn is_runtime_state_file(path: &Path, runtime_dirs: &[PathBuf]) -> bool {
    for dir in runtime_dirs {
        if is_within(path, dir) {
            let canonical_dir = dir.canonicalize().unwrap_or_else(|_| dir.clone());
            let canonical_path = path.canonicalize().unwrap_or_else(|_| path.to_path_buf());
            let relative = canonical_path.strip_prefix(&canonical_dir).unwrap_or(&canonical_path);
            let first = relative.components().next().and_then(|part| part.as_os_str().to_str());
            // Inline `data:` links are stored under `<runtime>/incoming` and are
            // ordinary documents; the instance state and other state files are not.
            if first != Some("incoming") {
                return true;
            }
        }
    }
    false
}

/// Convert a local `file:` address to a filesystem path.
///
/// Handles the three-slash form (`file:///C:/Dir/file.eqe`), the
/// `file://localhost/...` form, percent-encoded characters and Windows UNC
/// addresses (`file://server/share/file.eqe` -> `\\server\share\file.eqe`).
/// Remote hosts are rejected on systems that cannot open UNC paths here.
pub fn file_url_path(raw: &str) -> Result<String, HandoffError> {
    let text = raw.trim();
    if !text.to_ascii_lowercase().starts_with("file:") {
        return Err(HandoffError::bad("invalid_path", "Not a file address"));
    }
    let rest = &text[5..];
    let rest = rest.strip_prefix("//").unwrap_or(rest);
    let (authority, path_part) = match rest.find('/') {
        Some(pos) => (&rest[..pos], &rest[pos..]),
        None => (rest, ""),
    };
    if path_part.contains('?') || path_part.contains('#') {
        return Err(HandoffError::bad(
            "invalid_path",
            "File addresses cannot carry a query or fragment",
        ));
    }
    if !authority.is_empty() && !authority.eq_ignore_ascii_case("localhost") {
        if !cfg!(windows) {
            return Err(HandoffError::bad(
                "invalid_path",
                "Only local file addresses are accepted",
            ));
        }
        let decoded = percent_decode(path_part);
        if decoded.is_empty() || decoded == "/" {
            return Err(HandoffError::bad("invalid_path", "File address has no path"));
        }
        return Ok(format!(
            "\\\\{}{}",
            authority,
            decoded.replace('/', "\\")
        ));
    }
    let decoded = percent_decode(path_part);
    if decoded.is_empty() {
        return Err(HandoffError::bad("invalid_path", "File address has no path"));
    }
    // A URL path always starts with `/`; a Windows drive letter must not keep
    // that leading slash (`/C:/Dir` is not an absolute path on Windows).
    let bytes = decoded.as_bytes();
    if bytes.len() >= 3 && bytes[0] == b'/' && bytes[1].is_ascii_alphabetic() && bytes[2] == b':' {
        return Ok(decoded[1..].to_string());
    }
    Ok(decoded)
}

/// Resolve and validate a document path or `file:` address.
pub fn validate_document_path(
    raw: &str,
    allow_relative: bool,
    base_dir: Option<&Path>,
    runtime_dirs: &[PathBuf],
) -> Result<PathBuf, HandoffError> {
    if raw.is_empty() {
        return Err(HandoffError::bad("invalid_path", "Document path is empty"));
    }
    if raw.chars().count() > 4096 {
        return Err(HandoffError::bad("invalid_path", "Document path is too long"));
    }
    if raw.chars().any(|c| (c as u32) < 0x20 || c as u32 == 0x7f) {
        return Err(HandoffError::bad("invalid_path", "Document path contains control characters"));
    }
    let mut text = raw.to_string();
    if text.to_ascii_lowercase().starts_with("file:") {
        text = file_url_path(&text)?;
    }
    let candidate = PathBuf::from(&text);
    if !allow_relative && !candidate.is_absolute() {
        return Err(HandoffError::bad("relative_path", "Document path must be absolute"));
    }
    let candidate = if allow_relative && !candidate.is_absolute() {
        match base_dir {
            Some(base) => base.join(candidate),
            None => std::env::current_dir()
                .map_err(|err| HandoffError::bad("invalid_path", format!("Cannot resolve document path: {err}")))?
                .join(candidate),
        }
    } else {
        candidate
    };
    let resolved = match std::fs::canonicalize(&candidate) {
        Ok(path) => path,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => {
            let name = candidate
                .file_name()
                .map(|n| n.to_string_lossy().into_owned())
                .unwrap_or_else(|| "document".into());
            return Err(HandoffError::new(
                "file_not_found",
                format!("Document not found: {name}"),
                404,
            ));
        }
        Err(err) => {
            return Err(HandoffError::bad(
                "invalid_path",
                format!("Cannot resolve document path: {err}"),
            ))
        }
    };
    let meta = std::fs::metadata(&resolved)
        .map_err(|err| HandoffError::new("file_unreadable", format!("Cannot read document: {err}"), 403))?;
    if !meta.is_file() {
        return Err(HandoffError::bad("not_a_file", "Document path is not a regular file"));
    }
    let suffix = resolved
        .extension()
        .map(|e| format!(".{}", e.to_string_lossy().to_ascii_lowercase()))
        .unwrap_or_default();
    if !ALLOWED_EXTENSIONS.contains(&suffix.as_str()) {
        let shown = if suffix.is_empty() { "(none)".to_string() } else { suffix };
        let mut allowed = ALLOWED_EXTENSIONS.to_vec();
        allowed.sort();
        return Err(HandoffError::new(
            "unsupported_file_type",
            format!("Unsupported document type {shown}; expected one of: {}", allowed.join(", ")),
            415,
        ));
    }
    if meta.len() > MAX_DOCUMENT_BYTES {
        return Err(HandoffError::new(
            "file_too_large",
            format!("Document is larger than {} MiB", MAX_DOCUMENT_BYTES / (1024 * 1024)),
            413,
        ));
    }
    if is_runtime_state_file(&resolved, runtime_dirs) {
        return Err(HandoffError::new(
            "forbidden_path",
            "Runtime state files cannot be opened as documents",
            403,
        ));
    }
    Ok(resolved)
}

/// Format label of a document from its file name.
pub fn document_format(name: &str) -> &'static str {
    let lower = name.to_ascii_lowercase();
    if lower.ends_with(".eqe") || lower.ends_with(".fqeq") || lower.ends_with(".json") {
        "eqe"
    } else if lower.ends_with(".mml") || lower.ends_with(".xml") {
        "mathml"
    } else {
        "latex"
    }
}

/// Return `(text, sha256_hex, size_bytes)` for a validated document.
pub fn read_document(path: &Path) -> Result<(String, String, u64), HandoffError> {
    let raw = std::fs::read(path)
        .map_err(|err| HandoffError::new("file_unreadable", format!("Cannot read document: {err}"), 403))?;
    if raw.len() as u64 > MAX_DOCUMENT_BYTES {
        return Err(HandoffError::new(
            "file_too_large",
            format!("Document is larger than {} MiB", MAX_DOCUMENT_BYTES / (1024 * 1024)),
            413,
        ));
    }
    let text = match std::str::from_utf8(&raw) {
        Ok(text) => text.strip_prefix('\u{feff}').unwrap_or(text).to_string(),
        Err(_) => return Err(HandoffError::new("invalid_encoding", "Document is not valid UTF-8 text", 422)),
    };
    Ok((text, crate::payload::sha256_hex(&raw), raw.len() as u64))
}

// ---------------------------------------------------------------------------
// Pending request registry and event subscribers
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct HandoffRecord {
    pub id: String,
    pub path: String,
    pub name: String,
    pub title: String,
    pub mode: String,
    pub origin: String,
    pub format: String,
    pub size: u64,
    pub sha256: String,
    pub text: String,
    pub created_at: f64,
    pub expires_at: f64,
    pub claimed_by: Option<String>,
}

impl HandoffRecord {
    pub fn public(&self) -> Value {
        json!({
            "id": self.id,
            "name": self.name,
            "title": self.title,
            "mode": self.mode,
            "origin": self.origin,
            "format": self.format,
            "size": self.size,
            "sha256": self.sha256,
            "created_at": self.created_at,
        })
    }

    pub fn document(&self) -> Value {
        let mut map = match self.public() {
            Value::Object(map) => map,
            _ => Map::new(),
        };
        map.insert("text".into(), Value::String(self.text.clone()));
        map.insert("path".into(), Value::String(self.path.clone()));
        Value::Object(map)
    }
}

struct Subscriber {
    subscription_id: u64,
    client_id: String,
    tx: Sender<Value>,
    connected_at: f64,
    last_active: f64,
    closed: bool,
}

struct RegistryInner {
    records: HashMap<String, HandoffRecord>,
    seen: HashMap<String, f64>,
    subscribers: HashMap<String, Subscriber>,
    next_subscription_id: u64,
}

/// Thread-safe store of pending open requests and connected windows.
pub struct HandoffRegistry {
    ttl: f64,
    replay_ttl: f64,
    inner: Mutex<RegistryInner>,
}

impl Default for HandoffRegistry {
    fn default() -> Self {
        Self::new(REQUEST_TTL_SECONDS, REPLAY_TTL_SECONDS)
    }
}

impl HandoffRegistry {
    pub fn new(ttl: f64, replay_ttl: f64) -> Self {
        Self {
            ttl,
            replay_ttl,
            inner: Mutex::new(RegistryInner {
                records: HashMap::new(),
                seen: HashMap::new(),
                subscribers: HashMap::new(),
                next_subscription_id: 1,
            }),
        }
    }

    fn purge_locked(&self, inner: &mut RegistryInner, now: f64) {
        inner.records.retain(|_, record| record.expires_at > now);
        inner.seen.retain(|_, expiry| *expiry > now);
    }

    fn candidate_targets_locked(inner: &RegistryInner) -> Vec<String> {
        let mut active: Vec<&Subscriber> = inner.subscribers.values().filter(|s| !s.closed).collect();
        active.sort_by(|a, b| {
            b.last_active
                .partial_cmp(&a.last_active)
                .unwrap_or(std::cmp::Ordering::Equal)
                .then(
                    b.connected_at
                        .partial_cmp(&a.connected_at)
                        .unwrap_or(std::cmp::Ordering::Equal),
                )
        });
        active.into_iter().map(|s| s.client_id.clone()).collect()
    }

    /// Validate and store a new open request, delivering it to the most
    /// recently active window when the mode is `panel`.
    #[allow(clippy::too_many_arguments)]
    pub fn submit(
        &self,
        path: &Path,
        mode: &str,
        title: &str,
        origin: &str,
        request_id: &str,
        issued_at: &Value,
        now: Option<f64>,
        runtime_dirs: &[PathBuf],
    ) -> Result<(HandoffRecord, usize, Option<String>), HandoffError> {
        let now = now.unwrap_or_else(now_epoch);
        if !is_lower_hex_id(request_id) {
            return Err(HandoffError::bad(
                "invalid_request_id",
                "Field 'request_id' must be 32 hexadecimal characters",
            ));
        }
        let issued = match issued_at {
            Value::Number(n) => n.as_f64(),
            _ => None,
        }
        .ok_or_else(|| HandoffError::bad("invalid_issued_at", "Field 'issued_at' must be a Unix timestamp"))?;
        if (now - issued).abs() > CLOCK_SKEW_SECONDS {
            return Err(HandoffError::bad(
                "request_expired",
                "The open request is outside the accepted time window",
            ));
        }
        if !OPEN_MODES.contains(&mode) {
            return Err(HandoffError::bad("invalid_mode", "Field 'mode' must be 'panel' or 'window'"));
        }
        let title = if title.is_empty() {
            String::new()
        } else {
            clean_text(&Value::String(title.to_string()), 200, "title", None)?
        };
        let origin = if origin.is_empty() {
            String::new()
        } else {
            clean_text(&Value::String(origin.to_string()), 40, "origin", Some(is_valid_origin_tag))?
        };
        let resolved = validate_document_path(&path.to_string_lossy(), false, None, runtime_dirs)?;
        let (text, digest, size) = read_document(&resolved)?;
        let name = resolved
            .file_name()
            .map(|n| n.to_string_lossy().into_owned())
            .unwrap_or_default();
        let record = HandoffRecord {
            id: request_id.to_string(),
            path: resolved.to_string_lossy().into_owned(),
            name: name.clone(),
            title: if title.is_empty() {
                resolved
                    .file_stem()
                    .map(|s| s.to_string_lossy().into_owned())
                    .unwrap_or_default()
            } else {
                title
            },
            mode: mode.to_string(),
            origin,
            format: document_format(&name).to_string(),
            size,
            sha256: digest,
            text,
            created_at: now,
            expires_at: now + self.ttl,
            claimed_by: None,
        };
        let mut inner = self
            .inner
            .lock()
            .map_err(|_| HandoffError::new("internal_error", "Handoff registry is busy", 500))?;
        self.purge_locked(&mut inner, now);
        if inner.seen.contains_key(request_id) || inner.records.contains_key(request_id) {
            return Err(HandoffError::new(
                "replayed_request",
                "This open request has already been used",
                409,
            ));
        }
        let active_bytes: u64 = inner.records.values().map(|r| r.size).sum();
        if inner.records.len() >= MAX_PENDING_REQUESTS || active_bytes + size > MAX_PENDING_BYTES {
            return Err(HandoffError::new(
                "too_many_requests",
                "Too many pending open requests; close one first",
                429,
            ));
        }
        let mut record = record;
        let mut delivered = 0usize;
        let mut target_id: Option<String> = None;
        if mode == "panel" {
            let event = json!({
                "type": "open",
                "request": record.public(),
                "url": format!("/?handoff={}", record.id),
            });
            for client_id in Self::candidate_targets_locked(&inner) {
                let sent = match inner.subscribers.get(&client_id) {
                    Some(sub) => !sub.closed && sub.tx.send(event.clone()).is_ok(),
                    None => false,
                };
                if sent {
                    record.claimed_by = Some(client_id.clone());
                    delivered = 1;
                    target_id = Some(client_id);
                    break;
                }
            }
        }
        inner.records.insert(request_id.to_string(), record.clone());
        inner.seen.insert(request_id.to_string(), now + self.replay_ttl);
        Ok((record, delivered, target_id))
    }

    pub fn get(&self, request_id: &str, now: Option<f64>) -> Result<HandoffRecord, HandoffError> {
        if !is_lower_hex_id(request_id) {
            return Err(HandoffError::bad("invalid_request_id", "Malformed request id"));
        }
        let now = now.unwrap_or_else(now_epoch);
        let mut inner = self
            .inner
            .lock()
            .map_err(|_| HandoffError::new("internal_error", "Handoff registry is busy", 500))?;
        self.purge_locked(&mut inner, now);
        match inner.records.get(request_id) {
            Some(record) if record.expires_at > now => Ok(record.clone()),
            _ => Err(HandoffError::new(
                "unknown_request",
                "The open request is unknown or has expired",
                404,
            )),
        }
    }

    pub fn ack(&self, request_id: &str) -> Result<bool, HandoffError> {
        if !is_lower_hex_id(request_id) {
            return Err(HandoffError::bad("invalid_request_id", "Malformed request id"));
        }
        let mut inner = self
            .inner
            .lock()
            .map_err(|_| HandoffError::new("internal_error", "Handoff registry is busy", 500))?;
        Ok(inner.records.remove(request_id).is_some())
    }

    /// Register a window event stream. An existing subscriber with the same
    /// id is closed first.
    pub fn subscribe(&self, client_id: Option<&str>) -> Result<(String, Receiver<Value>), HandoffError> {
        let client_id = match client_id {
            Some(id) if !id.is_empty() => {
                if !is_lower_hex_id(id) {
                    return Err(HandoffError::bad(
                        "invalid_client_id",
                        "Client id must be 32 hexadecimal characters",
                    ));
                }
                id.to_string()
            }
            _ => random_hex(16),
        };
        let (tx, rx) = channel();
        let now = now_epoch();
        let mut inner = self
            .inner
            .lock()
            .map_err(|_| HandoffError::new("internal_error", "Handoff registry is busy", 500))?;
        if let Some(old) = inner.subscribers.remove(&client_id) {
            let _ = &old;
        }
        let subscription_id = inner.next_subscription_id;
        inner.next_subscription_id += 1;
        inner.subscribers.insert(
            client_id.clone(),
            Subscriber {
                subscription_id,
                client_id: client_id.clone(),
                tx,
                connected_at: now,
                last_active: now,
                closed: false,
            },
        );
        Ok((client_id, rx))
    }

    pub fn unsubscribe(&self, client_id: &str, subscription_id: u64) {
        let Ok(mut inner) = self.inner.lock() else { return };
        let matches = inner
            .subscribers
            .get(client_id)
            .map(|sub| sub.subscription_id == subscription_id)
            .unwrap_or(false);
        if matches {
            if let Some(mut sub) = inner.subscribers.remove(client_id) {
                sub.closed = true;
            }
        }
    }

    pub fn touch(&self, client_id: &str, now: Option<f64>) -> Result<bool, HandoffError> {
        if !is_lower_hex_id(client_id) {
            return Err(HandoffError::bad(
                "invalid_client_id",
                "Client id must be 32 hexadecimal characters",
            ));
        }
        let now = now.unwrap_or_else(now_epoch);
        let Ok(mut inner) = self.inner.lock() else { return Ok(false) };
        match inner.subscribers.get_mut(client_id) {
            Some(sub) if !sub.closed => {
                sub.last_active = now;
                Ok(true)
            }
            _ => Ok(false),
        }
    }

    pub fn pending_count(&self) -> usize {
        let now = now_epoch();
        let Ok(mut inner) = self.inner.lock() else { return 0 };
        self.purge_locked(&mut inner, now);
        inner.records.len()
    }

    pub fn subscriber_count(&self) -> usize {
        self.inner.lock().map(|inner| inner.subscribers.len()).unwrap_or(0)
    }

    fn subscriber_subscription_id(&self, client_id: &str) -> Option<u64> {
        self.inner
            .lock()
            .ok()
            .and_then(|inner| inner.subscribers.get(client_id).map(|sub| sub.subscription_id))
    }

    /// A point-in-time view of connected windows and pending requests.
    pub fn snapshot(&self) -> (usize, usize, Vec<Value>) {
        let now = now_epoch();
        let Ok(mut inner) = self.inner.lock() else {
            return (0, 0, Vec::new());
        };
        self.purge_locked(&mut inner, now);
        let pending = inner.records.len();
        let mut active: Vec<&Subscriber> = inner.subscribers.values().filter(|s| !s.closed).collect();
        active.sort_by(|a, b| {
            b.last_active
                .partial_cmp(&a.last_active)
                .unwrap_or(std::cmp::Ordering::Equal)
                .then(
                    b.connected_at
                        .partial_cmp(&a.connected_at)
                        .unwrap_or(std::cmp::Ordering::Equal),
                )
        });
        let clients = active
            .into_iter()
            .map(|sub| {
                json!({
                    "client_id": sub.client_id,
                    "connected_at": sub.connected_at,
                    "last_active": sub.last_active,
                })
            })
            .collect::<Vec<_>>();
        let subscribers = inner.subscribers.len();
        (pending, subscribers, clients)
    }
}

// ---------------------------------------------------------------------------
// HTTP handling
// ---------------------------------------------------------------------------

/// Response body for a handoff request: a byte buffer, nothing, or a writer
/// that streams server-sent events directly to the connection.
pub enum HandoffBody {
    Bytes(Vec<u8>),
    Empty,
    Stream(Box<dyn FnOnce(&mut dyn Write) + Send>),
}

pub struct HandoffResponse {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: HandoffBody,
}

impl HandoffResponse {
    pub fn json(status: u16, value: &Value) -> Self {
        let text = serde_json::to_string(value).unwrap_or_else(|_| "{}".to_string());
        Self {
            status,
            headers: vec![
                ("Content-Type".to_string(), "application/json; charset=utf-8".to_string()),
                ("Cache-Control".to_string(), "no-store".to_string()),
                ("X-Content-Type-Options".to_string(), "nosniff".to_string()),
            ],
            body: HandoffBody::Bytes(text.into_bytes()),
        }
    }

    pub fn stream(status: u16, content_type: &str, writer: impl FnOnce(&mut dyn Write) + Send + 'static) -> Self {
        Self {
            status,
            headers: vec![
                ("Content-Type".to_string(), content_type.to_string()),
                ("Cache-Control".to_string(), "no-store".to_string()),
                ("X-Content-Type-Options".to_string(), "nosniff".to_string()),
                ("Connection".to_string(), "close".to_string()),
            ],
            body: HandoffBody::Stream(Box::new(writer)),
        }
    }

    fn error(error: HandoffError) -> Self {
        let mut response = Self::json(
            error.status,
            &json!({"ok": false, "code": error.code, "error": error.message}),
        );
        if error.status == 401 {
            response
                .headers
                .push(("WWW-Authenticate".to_string(), "Bearer realm=\"Formularly\"".to_string()));
        }
        response
    }
}

fn reason_phrase(status: u16) -> &'static str {
    match status {
        200 => "OK",
        204 => "No Content",
        304 => "Not Modified",
        400 => "Bad Request",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        409 => "Conflict",
        411 => "Length Required",
        413 => "Payload Too Large",
        415 => "Unsupported Media Type",
        422 => "Unprocessable Entity",
        429 => "Too Many Requests",
        500 => "Internal Server Error",
        501 => "Not Implemented",
        503 => "Service Unavailable",
        _ => "Status",
    }
}

/// Write a handoff response to an accepted connection.
pub fn write_response<S: Write>(stream: &mut S, response: HandoffResponse, include_body: bool) -> std::io::Result<()> {
    let body_len = match &response.body {
        HandoffBody::Bytes(bytes) => bytes.len(),
        HandoffBody::Empty => 0,
        HandoffBody::Stream(_) => 0,
    };
    let streaming = matches!(response.body, HandoffBody::Stream(_));
    let mut head = format!("HTTP/1.1 {} {}\r\n", response.status, reason_phrase(response.status));
    let mut has_length = false;
    for (name, value) in &response.headers {
        if name.eq_ignore_ascii_case("content-length") {
            has_length = true;
        }
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    if !streaming && !has_length {
        head.push_str(&format!("Content-Length: {body_len}\r\n"));
    }
    if !response.headers.iter().any(|(name, _)| name.eq_ignore_ascii_case("connection")) {
        head.push_str("Connection: close\r\n");
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes())?;
    if include_body {
        match response.body {
            HandoffBody::Bytes(bytes) => {
                if !bytes.is_empty() {
                    stream.write_all(&bytes)?;
                }
            }
            HandoffBody::Empty => {}
            HandoffBody::Stream(writer) => {
                let writer_target: &mut dyn Write = stream;
                writer(writer_target);
            }
        }
    }
    stream.flush()
}

fn parse_host_header(value: &str) -> Option<(String, Option<u16>)> {
    let value = value.trim();
    if value.is_empty() {
        return None;
    }
    let (host, port_text) = if let Some(rest) = value.strip_prefix('[') {
        let end = rest.find(']')?;
        let host = rest[..end].to_ascii_lowercase();
        let tail = &rest[end + 1..];
        let port_text = if let Some(text) = tail.strip_prefix(':') {
            text
        } else if tail.is_empty() {
            ""
        } else {
            return None;
        };
        (host, port_text)
    } else {
        if value.matches(':').count() > 1 {
            return None;
        }
        let (host, port_text) = match value.split_once(':') {
            Some((host, port)) => (host, port),
            None => (value, ""),
        };
        (host.to_ascii_lowercase(), port_text)
    };
    if !LOOPBACK_HOSTS.contains(&host.as_str()) {
        return None;
    }
    if port_text.is_empty() {
        return Some((host, None));
    }
    if !port_text.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    Some((host, port_text.parse::<u16>().ok()))
}

/// Handoff state attached to the local server.
#[derive(Clone)]
pub struct HandoffContext {
    pub registry: Arc<HandoffRegistry>,
    pub token: String,
    pub instance_id: String,
    pub bind_host: String,
    pub port: u16,
    pub scheme: String,
    pub started_at: f64,
    pub sse_keepalive: f64,
    pub runtime_dirs: Vec<PathBuf>,
    pub stop: Arc<AtomicBool>,
}

impl HandoffContext {
    pub fn new(
        bind_host: &str,
        port: u16,
        scheme: &str,
        instance_id: &str,
        token: &str,
        runtime_dirs: Vec<PathBuf>,
        stop: Arc<AtomicBool>,
    ) -> Self {
        let mut dirs = runtime_dirs;
        let default_runtime = paths::runtime_dir(None);
        if !dirs.iter().any(|dir| dir == &default_runtime) {
            dirs.push(default_runtime);
        }
        let sse_keepalive = std::env::var("FORMULARLY_HANDOFF_KEEPALIVE")
            .ok()
            .and_then(|value| value.parse::<f64>().ok())
            .filter(|value| value.is_finite() && *value > 0.0 && *value <= 60.0)
            .unwrap_or(SSE_KEEPALIVE_SECONDS);
        Self {
            registry: Arc::new(HandoffRegistry::default()),
            token: token.to_string(),
            instance_id: instance_id.to_string(),
            bind_host: bind_host.to_string(),
            port,
            scheme: scheme.to_string(),
            started_at: now_epoch(),
            sse_keepalive,
            runtime_dirs: dirs,
            stop,
        }
    }

    fn bind_is_loopback(&self) -> bool {
        LOOPBACK_HOSTS.contains(&self.bind_host.to_ascii_lowercase().as_str())
    }

    fn host_ok(&self, request: &HttpRequest) -> bool {
        let Some(header) = request.header("host") else { return false };
        match parse_host_header(header) {
            Some((_host, Some(port))) => port == self.port,
            _ => false,
        }
    }

    fn allowed_origins(&self) -> Vec<String> {
        vec![
            format!("{}://127.0.0.1:{}", self.scheme, self.port),
            format!("{}://localhost:{}", self.scheme, self.port),
            format!("{}://[::1]:{}", self.scheme, self.port),
        ]
    }

    /// True for a request from the app's own page (loopback host with our
    /// port, same-origin fetch); other routes that hand out the user's data,
    /// such as reading the clipboard, use the same rule.
    pub fn is_own_page_request(&self, request: &HttpRequest) -> bool {
        self.same_origin_request(request)
    }

    fn same_origin_request(&self, request: &HttpRequest) -> bool {
        if !self.host_ok(request) {
            return false;
        }
        let site = request.header("sec-fetch-site").unwrap_or("").trim().to_ascii_lowercase();
        if !site.is_empty() && site != "same-origin" && site != "none" {
            return false;
        }
        let allowed = self.allowed_origins();
        if let Some(origin) = request.header("origin").map(|o| o.trim()).filter(|o| !o.is_empty()) {
            let normalized = origin.trim_end_matches('/').to_ascii_lowercase();
            return allowed.contains(&normalized);
        }
        if let Some(referer) = request.header("referer").map(|r| r.trim()).filter(|r| !r.is_empty()) {
            if let Some((scheme, rest)) = referer.split_once("://") {
                let host = rest.split('/').next().unwrap_or("");
                return allowed
                    .contains(&format!("{}://{}", scheme.to_ascii_lowercase(), host.to_ascii_lowercase()));
            }
            return false;
        }
        true
    }

    fn bearer_ok(&self, request: &HttpRequest) -> bool {
        let header = request.header("authorization").unwrap_or("");
        let (scheme, value) = match header.split_once(' ') {
            Some((s, v)) => (s, v),
            None => return false,
        };
        if !scheme.eq_ignore_ascii_case("bearer") {
            return false;
        }
        let value = value.trim();
        if value.is_empty() {
            return false;
        }
        constant_time_eq(value.as_bytes(), self.token.as_bytes())
    }

    /// Route one `/api/handoff/*` request. Never panics: unexpected conditions
    /// become JSON errors so the connection stays well formed.
    pub fn dispatch(&self, request: &HttpRequest) -> HandoffResponse {
        let result = match request.method.as_str() {
            "GET" | "HEAD" => self.dispatch_get(request),
            "POST" => self.dispatch_post(request),
            _ => Err(HandoffError::new("method_not_allowed", "Method not allowed", 405)),
        };
        match result {
            Ok(response) => response,
            Err(error) => HandoffResponse::error(error),
        }
    }

    fn dispatch_get(&self, request: &HttpRequest) -> Result<HandoffResponse, HandoffError> {
        if !self.bind_is_loopback() {
            return Err(HandoffError::new(
                "non_loopback_bind",
                "Handoff requests are only accepted on a loopback listener",
                403,
            ));
        }
        if !self.host_ok(request) {
            return Err(HandoffError::new("host_not_allowed", "Unexpected Host header", 403));
        }
        let path = request.path.as_str();
        if path == "/api/handoff/ping" {
            let (pending, subscribers, _clients) = self.registry.snapshot();
            return Ok(HandoffResponse::json(
                200,
                &json!({
                    "ok": true,
                    "name": "Formularly",
                    "version": PRODUCT_VERSION,
                    "instance_id": self.instance_id,
                    "pid": std::process::id(),
                    "handoff": 1,
                    "pending": pending,
                    "subscribers": subscribers,
                }),
            ));
        }
        if path == "/api/handoff/events" {
            if request.method != "GET" {
                return Err(HandoffError::new("method_not_allowed", "Method not allowed", 405));
            }
            if !self.same_origin_request(request) {
                return Err(HandoffError::new(
                    "forbidden_origin",
                    "Cross-origin requests are not allowed",
                    403,
                ));
            }
            let client_param = parse_query(&request.query)
                .into_iter()
                .find(|(key, _)| key == "client")
                .map(|(_, value)| value)
                .filter(|value| !value.is_empty());
            let (client_id, rx) = self.registry.subscribe(client_param.as_deref())?;
            let pending = self.registry.pending_count();
            let subscription_id = self
                .registry
                .subscriber_subscription_id(&client_id)
                .unwrap_or(0);
            let instance_id = self.instance_id.clone();
            let registry = Arc::clone(&self.registry);
            let keepalive = self.sse_keepalive;
            let stop = Arc::clone(&self.stop);
            let stream_client = client_id.clone();
            let response = HandoffResponse::stream(200, "text/event-stream; charset=utf-8", move |writer| {
                let hello = json!({
                    "type": "hello",
                    "client_id": stream_client,
                    "instance_id": instance_id,
                    "pending": pending,
                });
                if write_sse(writer, &hello).is_err() {
                    registry.unsubscribe(&stream_client, subscription_id);
                    return;
                }
                let mut last_write = Instant::now();
                loop {
                    if stop.load(Ordering::SeqCst) {
                        break;
                    }
                    match rx.recv_timeout(Duration::from_millis(500)) {
                        Ok(event) => {
                            if write_sse(writer, &event).is_err() {
                                break;
                            }
                            last_write = Instant::now();
                        }
                        Err(RecvTimeoutError::Timeout) => {
                            if last_write.elapsed().as_secs_f64() >= keepalive {
                                if writer.write_all(b": keepalive\n\n").is_err() || writer.flush().is_err() {
                                    break;
                                }
                                last_write = Instant::now();
                            }
                        }
                        Err(RecvTimeoutError::Disconnected) => break,
                    }
                }
                registry.unsubscribe(&stream_client, subscription_id);
            });
            return Ok(response);
        }
        if path == "/api/handoff/activity" || path == "/api/handoff/activity/" {
            if !self.same_origin_request(request) {
                return Err(HandoffError::new(
                    "forbidden_origin",
                    "Cross-origin requests are not allowed",
                    403,
                ));
            }
            let (pending, subscribers, clients) = self.registry.snapshot();
            return Ok(HandoffResponse::json(
                200,
                &json!({
                    "ok": true,
                    "pending": pending,
                    "subscribers": subscribers,
                    "clients": clients,
                }),
            ));
        }
        if path == "/api/handoff/session" {
            if !self.same_origin_request(request) {
                return Err(HandoffError::new(
                    "forbidden_origin",
                    "Cross-origin requests are not allowed",
                    403,
                ));
            }
            return Ok(HandoffResponse::json(
                200,
                &json!({
                    "ok": true,
                    "token": self.token,
                    "instance_id": self.instance_id,
                    "pid": std::process::id(),
                    "port": self.port,
                }),
            ));
        }
        if let Some(rest) = path.strip_prefix("/api/handoff/requests/") {
            if let Some(request_id) = rest.strip_suffix("/document") {
                if !self.same_origin_request(request) {
                    return Err(HandoffError::new(
                        "forbidden_origin",
                        "Cross-origin requests are not allowed",
                        403,
                    ));
                }
                let request_id = percent_decode(request_id);
                let record = self.registry.get(&request_id, None)?;
                let mut payload = Map::new();
                payload.insert("ok".into(), Value::Bool(true));
                payload.insert("request_id".into(), Value::String(record.id.clone()));
                if let Value::Object(doc) = record.document() {
                    for (key, value) in doc {
                        payload.insert(key, value);
                    }
                }
                return Ok(HandoffResponse::json(200, &Value::Object(payload)));
            }
        }
        Err(HandoffError::new("unknown_endpoint", "Unknown handoff endpoint", 404))
    }

    fn dispatch_post(&self, request: &HttpRequest) -> Result<HandoffResponse, HandoffError> {
        if !self.bind_is_loopback() {
            return Err(HandoffError::new(
                "non_loopback_bind",
                "Handoff requests are only accepted on a loopback listener",
                403,
            ));
        }
        if !self.host_ok(request) {
            return Err(HandoffError::new("host_not_allowed", "Unexpected Host header", 403));
        }
        let path = request.path.as_str();
        if path == "/api/handoff/open" {
            for key in TOKEN_QUERY_KEYS {
                if parse_query(&request.query).iter().any(|(k, _)| k == key) {
                    return Err(HandoffError::bad(
                        "token_in_url",
                        "Bearer tokens must be sent in the Authorization header, not in the URL",
                    ));
                }
            }
            if !self.bearer_ok(request) {
                return Err(HandoffError::new(
                    "authentication_failed",
                    "Missing or invalid bearer token",
                    401,
                ));
            }
            if !self.same_origin_request(request) {
                return Err(HandoffError::new(
                    "forbidden_origin",
                    "Cross-origin requests are not allowed",
                    403,
                ));
            }
            let content_type = request
                .header("content-type")
                .unwrap_or("")
                .split(';')
                .next()
                .unwrap_or("")
                .trim()
                .to_ascii_lowercase();
            if content_type != "application/json" {
                return Err(HandoffError::new(
                    "unsupported_media_type",
                    "Content-Type must be application/json",
                    415,
                ));
            }
            let payload = read_json_body(request, MAX_REQUEST_BYTES)?;
            let map = match payload.as_object() {
                Some(map) => map,
                None => return Err(HandoffError::bad("invalid_body", "Request body must be a JSON object")),
            };
            let mut unknown: Vec<&String> = map.keys().filter(|k| !BODY_FIELDS.contains(&k.as_str())).collect();
            unknown.sort();
            if !unknown.is_empty() {
                let names = unknown.iter().map(|s| s.as_str()).collect::<Vec<_>>().join(", ");
                return Err(HandoffError::bad("unknown_field", format!("Unknown field(s): {names}")));
            }
            for required in ["request_id", "path", "issued_at"] {
                if !map.contains_key(required) {
                    return Err(HandoffError::bad("missing_field", format!("Missing '{required}'")));
                }
            }
            let raw_path = match map.get("path") {
                Some(Value::String(s)) => s.clone(),
                _ => return Err(HandoffError::bad("invalid_path", "Field 'path' must be text")),
            };
            let mode = match map.get("mode").and_then(|v| v.as_str()) {
                Some(m) if !m.trim().is_empty() => m.trim().to_ascii_lowercase(),
                _ => DEFAULT_OPEN_MODE.to_string(),
            };
            let title = match map.get("title") {
                None | Some(Value::Null) => String::new(),
                Some(Value::String(s)) => s.clone(),
                Some(_) => return Err(HandoffError::bad("invalid_parameter", "Field 'title' must be text")),
            };
            let origin = match map.get("origin") {
                None | Some(Value::Null) => String::new(),
                Some(Value::String(s)) => s.clone(),
                Some(_) => return Err(HandoffError::bad("invalid_parameter", "Field 'origin' must be text")),
            };
            let request_id = match map.get("request_id") {
                Some(Value::String(s)) => s.clone(),
                _ => {
                    return Err(HandoffError::bad(
                        "invalid_request_id",
                        "Field 'request_id' must be 32 hexadecimal characters",
                    ))
                }
            };
            let issued_at = map.get("issued_at").cloned().unwrap_or(Value::Null);
            let (record, delivered, client_id) = self.registry.submit(
                Path::new(&raw_path),
                &mode,
                &title,
                &origin,
                &request_id,
                &issued_at,
                None,
                &self.runtime_dirs,
            )?;
            let window_url = format!("{}://127.0.0.1:{}/?handoff={}", self.scheme, self.port, record.id);
            return Ok(HandoffResponse::json(
                200,
                &json!({
                    "ok": true,
                    "request_id": record.id,
                    "mode": record.mode,
                    "action": if delivered > 0 { "delivered" } else { "open_url" },
                    "delivered": delivered,
                    "client_id": client_id,
                    "window_url": window_url,
                    "document_url": format!("/api/handoff/requests/{}/document", record.id),
                }),
            ));
        }
        if path == "/api/handoff/activity" || path == "/api/handoff/activity/" {
            if !self.same_origin_request(request) {
                return Err(HandoffError::new(
                    "forbidden_origin",
                    "Cross-origin requests are not allowed",
                    403,
                ));
            }
            let content_type = request
                .header("content-type")
                .unwrap_or("")
                .split(';')
                .next()
                .unwrap_or("")
                .trim()
                .to_ascii_lowercase();
            if content_type != "application/json" {
                return Err(HandoffError::new(
                    "unsupported_media_type",
                    "Content-Type must be application/json",
                    415,
                ));
            }
            let payload = read_json_body(request, MAX_REQUEST_BYTES)?;
            let map = match payload.as_object() {
                Some(map) => map,
                None => return Err(HandoffError::bad("invalid_body", "Expected a JSON object with only 'client_id'")),
            };
            if map.keys().any(|k| k != "client_id") {
                return Err(HandoffError::bad(
                    "invalid_body",
                    "Expected a JSON object with only 'client_id'",
                ));
            }
            let known = match map.get("client_id") {
                Some(Value::String(id)) => self.registry.touch(id, None)?,
                _ => false,
            };
            return Ok(HandoffResponse::json(200, &json!({"ok": true, "known": known})));
        }
        if let Some(rest) = path.strip_prefix("/api/handoff/requests/") {
            if let Some(request_id) = rest.strip_suffix("/ack") {
                if !self.same_origin_request(request) {
                    return Err(HandoffError::new(
                        "forbidden_origin",
                        "Cross-origin requests are not allowed",
                        403,
                    ));
                }
                let request_id = percent_decode(request_id);
                let removed = self.registry.ack(&request_id)?;
                return Ok(HandoffResponse::json(
                    200,
                    &json!({"ok": true, "request_id": request_id, "removed": removed}),
                ));
            }
        }
        Err(HandoffError::new("unknown_endpoint", "Unknown handoff endpoint", 404))
    }
}

fn write_sse(writer: &mut dyn Write, event: &Value) -> std::io::Result<()> {
    let payload = serde_json::to_string(event).unwrap_or_else(|_| "{}".into());
    writer.write_all(format!("data: {payload}\n\n").as_bytes())?;
    writer.flush()
}

fn read_json_body(request: &HttpRequest, limit: usize) -> Result<Value, HandoffError> {
    let raw_length = request.header("content-length");
    if raw_length.is_none() {
        return Err(HandoffError::new(
            "length_required",
            "Content-Length header is required",
            411,
        ));
    }
    if raw_length.and_then(|raw| raw.trim().parse::<usize>().ok()).is_none() {
        return Err(HandoffError::bad("invalid_content_length", "Invalid Content-Length header"));
    }
    if request.body.len() > limit {
        return Err(HandoffError::new(
            "request_too_large",
            format!("Request body exceeds {limit} bytes"),
            413,
        ));
    }
    if request.body.is_empty() {
        return Err(HandoffError::bad("invalid_json", "Request body is empty"));
    }
    if std::str::from_utf8(&request.body).is_err() {
        return Err(HandoffError::bad("invalid_json", "Invalid JSON body: not valid UTF-8"));
    }
    serde_json::from_slice::<Value>(&request.body)
        .map_err(|error| HandoffError::bad("invalid_json", format!("Invalid JSON body: {error}")))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("formularly-handoff-unit-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn write_doc(dir: &Path, name: &str, text: &str) -> PathBuf {
        let path = dir.join(name);
        std::fs::write(&path, text).unwrap();
        path
    }

    fn request(method: &str, target: &str, headers: &[(&str, &str)], body: &[u8]) -> HttpRequest {
        let (path, query) = match target.split_once('?') {
            Some((path, query)) => (path.to_string(), query.to_string()),
            None => (target.to_string(), String::new()),
        };
        HttpRequest {
            method: method.to_string(),
            target: target.to_string(),
            path,
            query,
            headers: headers.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect(),
            body: body.to_vec(),
        }
    }

    fn body_json(response: &HandoffResponse) -> Value {
        match &response.body {
            HandoffBody::Bytes(bytes) => serde_json::from_slice(bytes).unwrap(),
            _ => panic!("expected a JSON body"),
        }
    }

    fn file_url_for(path: &std::path::Path) -> String {
        let text = path.to_string_lossy().replace('\\', "/");
        let mut encoded = String::new();
        for byte in text.bytes() {
            let keep = byte.is_ascii_alphanumeric() || matches!(byte, b'/' | b'-' | b'_' | b'.' | b'~' | b':');
            if keep {
                encoded.push(byte as char);
            } else {
                encoded.push_str(&format!("%{byte:02X}"));
            }
        }
        if encoded.starts_with('/') {
            format!("file://{encoded}")
        } else {
            format!("file:///{encoded}")
        }
    }

    #[test]
    fn validates_document_paths() {
        let dir = temp_dir("paths");
        let runtime = dir.join("runtime");
        std::fs::create_dir_all(runtime.join("incoming")).unwrap();
        let runtime_dirs = vec![runtime.clone()];
        let doc = write_doc(&dir, "note.eqe", "{\"latex\":\"x^2\"}");
        assert_eq!(
            validate_document_path(doc.to_str().unwrap(), false, None, &runtime_dirs).unwrap(),
            doc.canonicalize().unwrap()
        );
        // A real file URL: three slashes, forward slashes and percent-encoded
        // characters, as Word and other hosts pass them on every system.
        let file_url = file_url_for(&doc);
        assert_eq!(
            validate_document_path(&file_url, false, None, &runtime_dirs).unwrap(),
            doc.canonicalize().unwrap()
        );
        // The `file://localhost/...` form is accepted as well.
        let localhost_url = file_url.replacen("file://", "file://localhost", 1);
        assert_eq!(
            validate_document_path(&localhost_url, false, None, &runtime_dirs).unwrap(),
            doc.canonicalize().unwrap()
        );
        // Only local hosts are accepted on systems without UNC file paths.
        let remote_url = file_url.replacen("file://", "file://remote.example", 1);
        if cfg!(windows) {
            let unc = file_url_path(&remote_url).unwrap();
            assert!(unc.starts_with("\\\\remote.example\\"), "{unc}");
        } else {
            assert_eq!(
                validate_document_path(&remote_url, false, None, &runtime_dirs)
                    .unwrap_err()
                    .code,
                "invalid_path"
            );
        }
        assert_eq!(
            validate_document_path("relative.eqe", false, None, &runtime_dirs).unwrap_err().code,
            "relative_path"
        );
        assert_eq!(
            validate_document_path(dir.join("missing.eqe").to_str().unwrap(), false, None, &runtime_dirs)
                .unwrap_err()
                .code,
            "file_not_found"
        );
        let exe = write_doc(&dir, "bad.exe", "x");
        assert_eq!(
            validate_document_path(exe.to_str().unwrap(), false, None, &runtime_dirs).unwrap_err().status,
            415
        );
        let state = write_doc(&runtime, "instance.json", "{}");
        assert_eq!(
            validate_document_path(state.to_str().unwrap(), false, None, &runtime_dirs).unwrap_err().code,
            "forbidden_path"
        );
        let incoming = write_doc(&runtime.join("incoming"), "link.tex", "x^2+1");
        assert!(validate_document_path(incoming.to_str().unwrap(), false, None, &runtime_dirs).is_ok());
        assert_eq!(
            validate_document_path("", false, None, &runtime_dirs).unwrap_err().code,
            "invalid_path"
        );
        assert_eq!(
            validate_document_path("a\nb", false, None, &runtime_dirs).unwrap_err().code,
            "invalid_path"
        );
        // A file address on another computer: host "server", share "share".
        let remote = "file://server/share/folder/eq%20one.tex".to_string();
        if cfg!(windows) {
            assert_eq!(file_url_path(&remote).unwrap(), "\\\\server\\share\\folder\\eq one.tex");
        } else {
            assert_eq!(
                validate_document_path(&remote, false, None, &runtime_dirs).unwrap_err().code,
                "invalid_path"
            );
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn registry_enforces_single_use_and_limits() {
        let dir = temp_dir("registry");
        let runtime_dirs = vec![dir.join("runtime")];
        let doc = write_doc(&dir, "eq.tex", "\\frac{1}{2}");
        let registry = HandoffRegistry::new(600.0, 900.0);
        let now = now_epoch();
        let id = "a".repeat(32);
        let issued = json!(now);
        let (record, delivered, client) = registry
            .submit(&doc, "panel", "", "", &id, &issued, Some(now), &runtime_dirs)
            .unwrap();
        assert_eq!(delivered, 0);
        assert_eq!(client, None);
        assert_eq!(record.format, "latex");
        assert_eq!(record.title, "eq");
        assert!(registry.get(&id, Some(now + 1.0)).is_ok());
        let replay = registry
            .submit(&doc, "panel", "", "", &id, &issued, Some(now), &runtime_dirs)
            .unwrap_err();
        assert_eq!((replay.code.as_str(), replay.status), ("replayed_request", 409));
        assert!(registry.ack(&id).unwrap());
        assert!(!registry.ack(&id).unwrap());
        let id2 = "b".repeat(32);
        registry
            .submit(&doc, "panel", "", "", &id2, &issued, Some(now), &runtime_dirs)
            .unwrap();
        assert_eq!(
            registry.get(&id2, Some(now + 601.0)).unwrap_err().status,
            404
        );
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn subscribers_receive_events_and_activity_orders_targets() {
        let dir = temp_dir("subscribers");
        let runtime_dirs = vec![dir.join("runtime")];
        let doc = write_doc(&dir, "eq.tex", "x");
        let registry = HandoffRegistry::new(600.0, 900.0);
        let client_a = "c".repeat(32);
        let client_b = "d".repeat(32);
        let (_id_a, rx_a) = registry.subscribe(Some(&client_a)).unwrap();
        let (_id_b, rx_b) = registry.subscribe(Some(&client_b)).unwrap();
        assert_eq!(registry.subscriber_count(), 2);
        let now = now_epoch();
        assert!(registry.touch(&client_a, Some(now + 5.0)).unwrap());
        let id = "e".repeat(32);
        let (record, delivered, target) = registry
            .submit(&doc, "panel", "", "word", &id, &json!(now + 5.0), Some(now + 5.0), &runtime_dirs)
            .unwrap();
        assert_eq!(delivered, 1);
        assert_eq!(target.as_deref(), Some(client_a.as_str()));
        let event = rx_a.recv_timeout(Duration::from_secs(1)).unwrap();
        assert_eq!(event["type"], "open");
        assert_eq!(event["request"]["id"], record.id);
        assert_eq!(event["url"], format!("/?handoff={id}"));
        assert!(rx_b.try_recv().is_err());
        assert!(!registry.touch(&"f".repeat(32), None).unwrap());
        let (pending, subscribers, clients) = registry.snapshot();
        assert_eq!((pending, subscribers, clients.len()), (1, 2, 2));
        assert_eq!(clients[0]["client_id"], client_a.as_str());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn http_dispatch_enforces_auth_origin_and_validates_requests() {
        let dir = temp_dir("http");
        let doc = write_doc(&dir, "quadratic.eqe", "{\"format\":\"equation-editor\",\"version\":1,\"latex\":\"x^2\"}");
        let stop = Arc::new(AtomicBool::new(false));
        let context = HandoffContext::new(
            "127.0.0.1",
            8765,
            "http",
            "0123456789abcdef0123456789abcdef",
            "secret-token",
            vec![dir.join("runtime")],
            stop,
        );
        let host = "127.0.0.1:8765";
        let ping = context.dispatch(&request("GET", "/api/handoff/ping", &[("Host", host)], &[]));
        assert_eq!(ping.status, 200);
        assert_eq!(body_json(&ping)["subscribers"], 0);
        let evil = context.dispatch(&request("GET", "/api/handoff/ping", &[("Host", "evil.example:8765")], &[]));
        assert_eq!(evil.status, 403);
        assert_eq!(body_json(&evil)["code"], "host_not_allowed");
        let wrong_port = context.dispatch(&request("GET", "/api/handoff/ping", &[("Host", "127.0.0.1:1")], &[]));
        assert_eq!(wrong_port.status, 403);

        let session = context.dispatch(&request("GET", "/api/handoff/session", &[("Host", host)], &[]));
        assert_eq!(session.status, 200);
        assert_eq!(body_json(&session)["token"], "secret-token");
        let foreign_session = context.dispatch(&request(
            "GET",
            "/api/handoff/session",
            &[("Host", host), ("Origin", "http://evil.example")],
            &[],
        ));
        assert_eq!(foreign_session.status, 403);

        let now = now_epoch().floor() as i64;
        let payload = json!({"request_id": "a".repeat(32), "path": doc.to_str().unwrap(), "mode": "panel", "issued_at": now});
        let body = serde_json::to_vec(&payload).unwrap();
        let unauthorized = context.dispatch(&request(
            "POST",
            "/api/handoff/open",
            &[("Host", host), ("Content-Type", "application/json"), ("Content-Length", &body.len().to_string())],
            &body,
        ));
        assert_eq!(unauthorized.status, 401);
        assert!(unauthorized
            .headers
            .iter()
            .any(|(k, v)| k.eq_ignore_ascii_case("www-authenticate") && v.contains("Bearer")));
        let token_url = context.dispatch(&request(
            "POST",
            "/api/handoff/open?token=secret-token",
            &[
                ("Host", host),
                ("Authorization", "Bearer secret-token"),
                ("Content-Type", "application/json"),
                ("Content-Length", &body.len().to_string()),
            ],
            &body,
        ));
        assert_eq!(token_url.status, 400);
        assert_eq!(body_json(&token_url)["code"], "token_in_url");
        let opened = context.dispatch(&request(
            "POST",
            "/api/handoff/open",
            &[
                ("Host", host),
                ("Authorization", "Bearer secret-token"),
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", &body.len().to_string()),
            ],
            &body,
        ));
        assert_eq!(opened.status, 200);
        let opened_json = body_json(&opened);
        assert_eq!(opened_json["action"], "open_url");
        let request_id = opened_json["request_id"].as_str().unwrap().to_string();
        assert_eq!(opened_json["window_url"], format!("http://127.0.0.1:8765/?handoff={request_id}"));
        let document = context.dispatch(&request(
            "GET",
            &format!("/api/handoff/requests/{request_id}/document"),
            &[("Host", host)],
            &[],
        ));
        assert_eq!(document.status, 200);
        let doc_json = body_json(&document);
        assert_eq!(doc_json["format"], "eqe");
        assert_eq!(doc_json["name"], "quadratic.eqe");
        assert!(doc_json["text"].as_str().unwrap().contains("x^2"));
        let activity_body = b"{\"client_id\":\"cccccccccccccccccccccccccccccccc\"}";
        let activity = context.dispatch(&request(
            "POST",
            "/api/handoff/activity",
            &[
                ("Host", host),
                ("Content-Type", "application/json"),
                ("Content-Length", &activity_body.len().to_string()),
            ],
            activity_body,
        ));
        assert_eq!(activity.status, 200);
        assert_eq!(body_json(&activity)["known"], false);
        let snapshot = context.dispatch(&request("GET", "/api/handoff/activity", &[("Host", host)], &[]));
        assert_eq!(snapshot.status, 200);
        assert_eq!(body_json(&snapshot)["pending"], 1);
        let ack = context.dispatch(&request(
            "POST",
            &format!("/api/handoff/requests/{request_id}/ack"),
            &[("Host", host), ("Content-Length", "2")],
            b"{}",
        ));
        assert_eq!(ack.status, 200);
        assert_eq!(body_json(&ack)["removed"], true);
        let missing = context.dispatch(&request(
            "GET",
            &format!("/api/handoff/requests/{request_id}/document"),
            &[("Host", host)],
            &[],
        ));
        assert_eq!(missing.status, 404);
        let unknown = context.dispatch(&request("GET", "/api/handoff/unknown", &[("Host", host)], &[]));
        assert_eq!(unknown.status, 404);
        assert_eq!(body_json(&unknown)["code"], "unknown_endpoint");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn file_addresses_parse_windows_drives_and_unc_paths() {
        assert_eq!(file_url_path("file:///C:/Users/me/Dir/eq.eqe").unwrap(), "C:/Users/me/Dir/eq.eqe");
        assert_eq!(
            file_url_path("file://localhost/C:/Users/me/My%20Equation.eqe").unwrap(),
            "C:/Users/me/My Equation.eqe"
        );
        assert_eq!(file_url_path("file:///tmp/equation.eqe").unwrap(), "/tmp/equation.eqe");
        if cfg!(windows) {
            assert_eq!(
                file_url_path("file://server/share/eq.eqe").unwrap(),
                "\\\\server\\share\\eq.eqe"
            );
            assert!(file_url_path("file:///D:/Users/me/eq.eqe")
                .map(|path| std::path::Path::new(&path).is_absolute())
                .unwrap_or(false));
        } else {
            assert_eq!(
                file_url_path("file://server/share/eq.eqe").unwrap_err().code,
                "invalid_path"
            );
        }
        assert_eq!(file_url_path("file:///C:/bad?x=1").unwrap_err().code, "invalid_path");
        assert_eq!(file_url_path("file:///C:/bad#frag").unwrap_err().code, "invalid_path");
        assert_eq!(file_url_path("file://").unwrap_err().code, "invalid_path");
    }

    #[test]
    fn host_header_parser_accepts_only_loopback() {
        assert_eq!(parse_host_header("127.0.0.1:8765"), Some(("127.0.0.1".into(), Some(8765))));
        assert_eq!(parse_host_header("LOCALHOST:8765"), Some(("localhost".into(), Some(8765))));
        assert_eq!(parse_host_header("[::1]:8765"), Some(("::1".into(), Some(8765))));
        assert_eq!(parse_host_header("127.0.0.1"), Some(("127.0.0.1".into(), None)));
        for bad in ["", "evil.example:80", "evil.example", "127.0.0.1:abc", "::1:80", "127.0.0.1:80:90"] {
            assert_eq!(parse_host_header(bad), None, "{bad}");
        }
    }
}
