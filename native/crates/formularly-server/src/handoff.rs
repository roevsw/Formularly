//! Authenticated local handoff between the OS protocol handler and a running
//! Formularly server (`/api/handoff/*`).
//!
//! An external request - a `formularly://edit?...` address, a `file://`
//! address or an `.eqe` path - is validated here and delivered to a running
//! server over a loopback-only HTTP API protected by a per-launch bearer
//! token. The server keeps a small registry of pending open requests. Pages
//! served by the same server pick a request up from the event stream (panel
//! mode) or load it by id from a newly opened window (window mode).
//!
//! Routes:
//!
//! * `GET  /api/handoff/ping` - liveness and pending counts (no auth).
//! * `GET  /api/handoff/events?client=<id>` - server-sent events.
//! * `GET  /api/handoff/session` - the bearer token for the page (same origin).
//! * `POST /api/handoff/open` - submit an open request (bearer token).
//! * `POST /api/handoff/activity` - mark a window as the most recent one.
//! * `GET  /api/handoff/requests/<id>/document` - the document text.
//! * `POST /api/handoff/requests/<id>/ack` - mark a request as handled.

use crate::http::{Request, Response};
use crate::settings::{is_private_file, runtime_dir};
use crate::util::{
    atomic_write, constant_time_eq, now_unix, percent_decode, percent_encode, sha256_hex,
};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU16, Ordering};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

pub const PROTOCOL: &str = "formularly";
pub const URL_HOSTS: [&str; 2] = ["edit", "open"];
pub const OPEN_MODES: [&str; 2] = ["panel", "window"];
pub const DEFAULT_OPEN_MODE: &str = "panel";
pub const ALLOWED_EXTENSIONS: [&str; 7] = [".eqe", ".json", ".tex", ".latex", ".txt", ".mml", ".xml"];
pub const MAX_DOCUMENT_BYTES: u64 = 5 * 1024 * 1024;
pub const MAX_REQUEST_BYTES: usize = 64 * 1024;
pub const MAX_PENDING_REQUESTS: usize = 32;
pub const MAX_PENDING_BYTES: u64 = 32 * 1024 * 1024;
pub const REQUEST_TTL_SECONDS: f64 = 600.0;
pub const REPLAY_TTL_SECONDS: f64 = 900.0;
pub const CLOCK_SKEW_SECONDS: f64 = 300.0;
pub const STATE_FORMAT: &str = "formularly-instance-v1";
pub const STATE_FILENAME: &str = "instance.json";
pub const HANDOFF_API_PREFIX: &str = "/api/handoff/";
pub const SSE_KEEPALIVE_SECONDS: f64 = 15.0;

const LOOPBACK_HOSTS: [&str; 3] = ["127.0.0.1", "localhost", "::1"];
const TOKEN_QUERY_KEYS: [&str; 4] = ["token", "access_token", "api_key", "key"];
const BODY_FIELDS: [&str; 6] = ["request_id", "path", "mode", "title", "origin", "issued_at"];

/// An error with a stable code, a human message and an HTTP status.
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

fn is_hex_id(text: &str) -> bool {
    text.len() == 32 && text.bytes().all(|b| b.is_ascii_hexdigit())
}

fn is_valid_origin_tag(text: &str) -> bool {
    !text.is_empty()
        && text.len() <= 40
        && text
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
}

fn clean_text(value: &Value, limit: usize, field: &str, pattern: Option<fn(&str) -> bool>) -> Result<String, HandoffError> {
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
        _ => false,
    }
}

/// Decode the part after `file:` into a local filesystem path.
///
/// `windows` selects Windows path rules so the same logic can be exercised on
/// every platform: a drive letter is local (`file:///C:/x` and `file://C:/x`
/// both name `C:/x`), anything else before the first slash is a host and is
/// refused unless it is `localhost`.
fn decode_file_url(rest: &str, windows: bool) -> Result<String, HandoffError> {
    let rest = rest.strip_prefix("//").unwrap_or(rest);
    let (authority, path_part) = match rest.find('/') {
        Some(pos) => (&rest[..pos], &rest[pos..]),
        None => (rest, ""),
    };
    let bytes = authority.as_bytes();
    let drive_authority = windows
        && bytes.len() == 2
        && bytes[0].is_ascii_alphabetic()
        && bytes[1] == b':';
    if !authority.is_empty() && authority != "localhost" && !drive_authority {
        return Err(HandoffError::bad(
            "invalid_path",
            "Only local file addresses are accepted",
        ));
    }
    if path_part.contains('?') || path_part.contains('#') {
        return Err(HandoffError::bad(
            "invalid_path",
            "File addresses cannot carry a query or fragment",
        ));
    }
    let mut decoded = percent_decode(path_part);
    if drive_authority {
        decoded = format!("{authority}{decoded}");
    } else if windows {
        let raw = decoded.as_bytes();
        if raw.len() >= 3 && raw[0] == b'/' && raw[1].is_ascii_alphabetic() && raw[2] == b':' {
            decoded = decoded[1..].to_string();
        }
    }
    if decoded.is_empty() || decoded == "/" {
        return Err(HandoffError::bad("invalid_path", "File address has no path"));
    }
    Ok(decoded)
}

/// Resolve and validate a document path or `file:` address.
pub fn validate_document_path(
    raw: &str,
    allow_relative: bool,
    base_dir: Option<&Path>,
) -> Result<PathBuf, HandoffError> {
    if raw.is_empty() {
        return Err(HandoffError::bad("invalid_path", "Document path is empty"));
    }
    if raw.chars().count() > 4096 {
        return Err(HandoffError::bad("invalid_path", "Document path is too long"));
    }
    if raw.chars().any(|c| (c as u32) < 0x20 || c as u32 == 0x7f) {
        return Err(HandoffError::bad(
            "invalid_path",
            "Document path contains control characters",
        ));
    }
    let mut text = raw.to_string();
    if text.to_ascii_lowercase().starts_with("file:") {
        text = decode_file_url(&text[5..], cfg!(windows))?;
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
    let runtime = runtime_dir(false);
    if is_within(&resolved, &runtime) {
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
    if lower.ends_with(".eqe") || lower.ends_with(".json") {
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
    Ok((text, sha256_hex(&raw), raw.len() as u64))
}

// ---------------------------------------------------------------------------
// formularly://edit links
// ---------------------------------------------------------------------------

/// A parsed and validated `formularly://edit?...` address.
#[derive(Debug, Clone, PartialEq)]
pub struct ParsedHandoffUrl {
    pub action: String,
    pub path: PathBuf,
    pub mode: String,
    pub title: String,
    pub origin: String,
    pub request_id: Option<String>,
}

/// Parse and validate a `formularly://edit?...` address.
pub fn parse_handoff_url(
    raw: &str,
    base_dir: Option<&Path>,
    default_mode: Option<&str>,
) -> Result<ParsedHandoffUrl, HandoffError> {
    let mut text = raw.trim().to_string();
    if text.len() >= 2 {
        let first = text.chars().next().unwrap();
        let last = text.chars().last().unwrap();
        if first == last && (first == '"' || first == '\'') {
            text = text[1..text.len() - 1].trim().to_string();
        }
    }
    if text.is_empty() {
        return Err(HandoffError::bad("invalid_url", "Address is empty"));
    }
    if text.len() > 8192 {
        return Err(HandoffError::bad("invalid_url", "Address is too long"));
    }
    if text.chars().any(|c| (c as u32) < 0x20 || c as u32 == 0x7f) {
        return Err(HandoffError::bad("invalid_url", "Address contains control characters"));
    }
    let (scheme, rest) = text
        .split_once("://")
        .ok_or_else(|| HandoffError::bad("unsupported_scheme", format!("Expected a {PROTOCOL}:// address")))?;
    if scheme.to_ascii_lowercase() != PROTOCOL {
        return Err(HandoffError::bad(
            "unsupported_scheme",
            format!("Expected a {PROTOCOL}:// address"),
        ));
    }
    if rest.contains('@') {
        return Err(HandoffError::bad(
            "invalid_url",
            "Credentials are not allowed in an edit address",
        ));
    }
    let (action_part, tail) = match rest.find(['/', '?', '#']) {
        Some(pos) => (&rest[..pos], &rest[pos..]),
        None => (rest, ""),
    };
    let action = action_part.to_ascii_lowercase();
    if !URL_HOSTS.contains(&action.as_str()) {
        return Err(HandoffError::bad(
            "invalid_action",
            format!("Unknown action {action:?}; expected one of: {}", URL_HOSTS.join(", ")),
        ));
    }
    if tail.starts_with('/') {
        let path_part = tail.split(['?', '#']).next().unwrap_or("");
        if path_part != "/" && !path_part.is_empty() {
            return Err(HandoffError::bad(
                "invalid_url",
                "Unexpected path in edit address; pass the document in the file parameter",
            ));
        }
    }
    if tail.contains('#') {
        return Err(HandoffError::bad("invalid_url", "Fragments are not allowed in an edit address"));
    }
    let query = tail.split_once('?').map(|(_, q)| q).unwrap_or("");
    if query.is_empty() {
        return Err(HandoffError::bad("missing_parameter", "Missing 'file' parameter"));
    }
    let mut params: Vec<(String, String)> = Vec::new();
    for (key, value) in crate::util::parse_query(query) {
        if params.iter().any(|(k, _)| *k == key) {
            return Err(HandoffError::bad(
                "duplicate_parameter",
                format!("Parameter '{key}' is given more than once"),
            ));
        }
        params.push((key, value));
    }
    let allowed = ["file", "path", "mode", "title", "origin", "id"];
    if let Some((unknown, _)) = params.iter().find(|(k, _)| !allowed.contains(&k.as_str())) {
        return Err(HandoffError::bad(
            "unknown_parameter",
            format!("Unknown parameter(s): {unknown}"),
        ));
    }
    if params.iter().any(|(k, _)| k == "file") && params.iter().any(|(k, _)| k == "path") {
        return Err(HandoffError::bad(
            "duplicate_parameter",
            "Use either 'file' or 'path', not both",
        ));
    }
    let get = |name: &str| params.iter().find(|(k, _)| k == name).map(|(_, v)| v.clone());
    let raw_path = get("file").or_else(|| get("path")).unwrap_or_default();
    if raw_path.is_empty() {
        return Err(HandoffError::bad("missing_parameter", "Missing 'file' parameter"));
    }
    let mode = get("mode")
        .filter(|m| !m.trim().is_empty())
        .unwrap_or_else(|| default_mode.unwrap_or(DEFAULT_OPEN_MODE).to_string())
        .trim()
        .to_ascii_lowercase();
    if !OPEN_MODES.contains(&mode.as_str()) {
        return Err(HandoffError::bad(
            "invalid_mode",
            format!("Unknown mode {mode:?}; expected 'panel' or 'window'"),
        ));
    }
    let title = match get("title") {
        Some(t) if !t.trim().is_empty() => clean_text(&Value::String(t), 200, "title", None)?,
        _ => String::new(),
    };
    let origin = match get("origin") {
        Some(o) if !o.trim().is_empty() => {
            clean_text(&Value::String(o), 40, "origin", Some(is_valid_origin_tag))?
        }
        _ => String::new(),
    };
    let request_id = match get("id") {
        Some(id) if !id.trim().is_empty() => {
            let lowered = id.trim().to_ascii_lowercase();
            if !is_hex_id(&lowered) {
                return Err(HandoffError::bad(
                    "invalid_request_id",
                    "Parameter 'id' must be 32 hexadecimal characters",
                ));
            }
            Some(lowered)
        }
        _ => None,
    };
    let resolved = validate_document_path(&raw_path, false, base_dir)?;
    Ok(ParsedHandoffUrl {
        action,
        path: resolved,
        mode,
        title,
        origin,
        request_id,
    })
}

/// Build a percent-encoded `formularly://` address for `path`.
pub fn build_handoff_url(
    path: &str,
    mode: &str,
    origin: &str,
    title: &str,
    action: &str,
) -> Result<String, HandoffError> {
    if !URL_HOSTS.contains(&action) {
        return Err(HandoffError::bad("invalid_action", format!("Unknown action {action:?}")));
    }
    if !OPEN_MODES.contains(&mode) {
        return Err(HandoffError::bad(
            "invalid_mode",
            format!("Unknown mode {mode:?}; expected 'panel' or 'window'"),
        ));
    }
    let mut params = vec![("file", path.to_string()), ("mode", mode.to_string())];
    if !origin.is_empty() {
        if !is_valid_origin_tag(origin) || origin.len() > 40 {
            return Err(HandoffError::bad("invalid_parameter", "origin has an unsupported format"));
        }
        params.push(("origin", origin.to_string()));
    }
    if !title.is_empty() {
        if title.chars().count() > 200 {
            return Err(HandoffError::bad("invalid_parameter", "title is longer than 200 characters"));
        }
        params.push(("title", title.to_string()));
    }
    let query = params
        .iter()
        .map(|(k, v)| format!("{k}={}", percent_encode(v)))
        .collect::<Vec<_>>()
        .join("&");
    Ok(format!("{PROTOCOL}://{action}?{query}"))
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
    pub fn submit(
        &self,
        path: &Path,
        mode: &str,
        title: &str,
        origin: &str,
        request_id: &str,
        issued_at: &Value,
        now: Option<f64>,
    ) -> Result<(HandoffRecord, usize, Option<String>), HandoffError> {
        let now = now.unwrap_or_else(now_unix);
        if !is_hex_id(request_id) {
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
        let resolved = validate_document_path(&path.to_string_lossy(), false, None)?;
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
        let mut inner = self.inner.lock().unwrap();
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
        if !is_hex_id(request_id) {
            return Err(HandoffError::bad("invalid_request_id", "Malformed request id"));
        }
        let now = now.unwrap_or_else(now_unix);
        let mut inner = self.inner.lock().unwrap();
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
        if !is_hex_id(request_id) {
            return Err(HandoffError::bad("invalid_request_id", "Malformed request id"));
        }
        let mut inner = self.inner.lock().unwrap();
        Ok(inner.records.remove(request_id).is_some())
    }

    /// Register a window event stream. An existing subscriber with the same
    /// id is closed first.
    pub fn subscribe(&self, client_id: Option<&str>) -> Result<(String, Receiver<Value>), HandoffError> {
        let client_id = match client_id {
            Some(id) => {
                if !is_hex_id(id) {
                    return Err(HandoffError::bad(
                        "invalid_client_id",
                        "Client id must be 32 hexadecimal characters",
                    ));
                }
                id.to_string()
            }
            None => crate::util::random_hex_id(16),
        };
        let (tx, rx) = channel();
        let now = now_unix();
        let mut inner = self.inner.lock().unwrap();
        if let Some(old) = inner.subscribers.remove(&client_id) {
            let _ = &old;
        }
        inner.subscribers.insert(
            client_id.clone(),
            Subscriber {
                client_id: client_id.clone(),
                tx,
                connected_at: now,
                last_active: now,
                closed: false,
            },
        );
        Ok((client_id, rx))
    }

    pub fn unsubscribe(&self, client_id: &str) {
        let mut inner = self.inner.lock().unwrap();
        if let Some(mut sub) = inner.subscribers.remove(client_id) {
            sub.closed = true;
        }
    }

    pub fn touch(&self, client_id: &str, now: Option<f64>) -> Result<bool, HandoffError> {
        if !is_hex_id(client_id) {
            return Err(HandoffError::bad(
                "invalid_client_id",
                "Client id must be 32 hexadecimal characters",
            ));
        }
        let now = now.unwrap_or_else(now_unix);
        let mut inner = self.inner.lock().unwrap();
        match inner.subscribers.get_mut(client_id) {
            Some(sub) if !sub.closed => {
                sub.last_active = now;
                Ok(true)
            }
            _ => Ok(false),
        }
    }

    pub fn pending_count(&self) -> usize {
        let now = now_unix();
        let mut inner = self.inner.lock().unwrap();
        self.purge_locked(&mut inner, now);
        inner.records.len()
    }

    pub fn subscriber_count(&self) -> usize {
        self.inner.lock().unwrap().subscribers.len()
    }
}

// ---------------------------------------------------------------------------
// Instance state file
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq)]
pub struct InstanceState {
    pub instance_id: String,
    pub pid: u32,
    pub host: String,
    pub port: u16,
    pub scheme: String,
    pub token: String,
    pub version: String,
    pub started_at: f64,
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

    pub fn to_value(&self) -> Value {
        json!({
            "format": STATE_FORMAT,
            "instance_id": self.instance_id,
            "pid": self.pid,
            "host": self.host,
            "port": self.port,
            "scheme": self.scheme,
            "token": self.token,
            "version": self.version,
            "started_at": self.started_at,
        })
    }

    pub fn from_value(value: &Value) -> Result<InstanceState, HandoffError> {
        let map = value
            .as_object()
            .ok_or_else(|| HandoffError::new("invalid_state_file", "Instance state is not a JSON object", 500))?;
        if map.get("format").and_then(|v| v.as_str()) != Some(STATE_FORMAT) {
            return Err(HandoffError::new(
                "invalid_state_file",
                "Instance state has an unsupported format",
                500,
            ));
        }
        let text = |key: &str| {
            map.get(key)
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
                .ok_or_else(|| HandoffError::new("invalid_state_file", format!("Instance state is missing '{key}'"), 500))
        };
        let port = map
            .get("port")
            .and_then(|v| v.as_u64())
            .filter(|p| *p <= 65535)
            .ok_or_else(|| HandoffError::new("invalid_state_file", "Instance state has an invalid port", 500))? as u16;
        let pid = map
            .get("pid")
            .and_then(|v| v.as_u64())
            .ok_or_else(|| HandoffError::new("invalid_state_file", "Instance state has an invalid pid", 500))? as u32;
        let scheme = text("scheme")?;
        if scheme != "http" && scheme != "https" {
            return Err(HandoffError::new(
                "invalid_state_file",
                "Instance state has an unsupported scheme",
                500,
            ));
        }
        Ok(InstanceState {
            instance_id: text("instance_id")?,
            pid,
            host: text("host")?,
            port,
            scheme,
            token: text("token")?,
            version: text("version")?,
            started_at: map.get("started_at").and_then(|v| v.as_f64()).unwrap_or(0.0),
        })
    }
}

pub fn state_path(override_dir: Option<&Path>) -> PathBuf {
    match override_dir {
        Some(dir) => dir.join(STATE_FILENAME),
        None => runtime_dir(true).join(STATE_FILENAME),
    }
}

/// Read the instance state file, or `None` when it does not exist.
pub fn read_instance_state(override_dir: Option<&Path>) -> Result<Option<InstanceState>, HandoffError> {
    let path = state_path(override_dir);
    let symlink_meta = match std::fs::symlink_metadata(&path) {
        Ok(meta) => meta,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(err) => {
            return Err(HandoffError::new(
                "state_unreadable",
                format!("Cannot read instance state {}: {err}", path.display()),
                500,
            ))
        }
    };
    if symlink_meta.file_type().is_symlink() {
        return Err(HandoffError::new(
            "invalid_state_file",
            "Instance state file must not be a symbolic link",
            500,
        ));
    }
    if !is_private_file(&path) {
        return Err(HandoffError::new(
            "unsafe_state_file",
            "Instance state file is accessible by other users",
            500,
        ));
    }
    let raw = std::fs::read(&path).map_err(|err| {
        HandoffError::new(
            "state_unreadable",
            format!("Cannot read instance state {}: {err}", path.display()),
            500,
        )
    })?;
    if raw.len() > MAX_REQUEST_BYTES {
        return Err(HandoffError::new(
            "invalid_state_file",
            "Instance state file is too large",
            500,
        ));
    }
    let value: Value = serde_json::from_slice(&raw)
        .map_err(|err| HandoffError::new("invalid_state_file", format!("Instance state is not valid JSON: {err}"), 500))?;
    InstanceState::from_value(&value).map(Some)
}

/// Write the instance state file for a running server.
pub fn write_instance_state(
    instance_id: &str,
    host: &str,
    port: u16,
    scheme: &str,
    token: &str,
    started_at: f64,
    override_dir: Option<&Path>,
) -> Result<InstanceState, HandoffError> {
    let host_value = if LOOPBACK_HOSTS.contains(&host) { host } else { "127.0.0.1" };
    let state = InstanceState {
        instance_id: instance_id.to_string(),
        pid: std::process::id(),
        host: host_value.to_string(),
        port,
        scheme: scheme.to_string(),
        token: token.to_string(),
        version: formularly_core::PRODUCT_VERSION.to_string(),
        started_at,
    };
    let mut text = serde_json::to_string_pretty(&state.to_value()).unwrap_or_default();
    text.push('\n');
    atomic_write(&state_path(override_dir), text.as_bytes(), 0o600).map_err(|err| {
        HandoffError::new(
            "state_unwritable",
            format!("Cannot write instance state: {err}"),
            500,
        )
    })?;
    Ok(state)
}

/// Remove the state file only when it still belongs to `state`.
pub fn remove_instance_state(state: &InstanceState, override_dir: Option<&Path>) -> bool {
    let current = match read_instance_state(override_dir) {
        Ok(Some(current)) => current,
        _ => return false,
    };
    if current.instance_id != state.instance_id || current.token != state.token {
        return false;
    }
    std::fs::remove_file(state_path(override_dir)).is_ok()
}

// ---------------------------------------------------------------------------
// HTTP glue
// ---------------------------------------------------------------------------

/// Handoff state attached to the HTTP server: the pending registry, the
/// bearer token pages use for the same-origin endpoints, and the listener
/// address the `Host` header is checked against.
#[derive(Clone)]
pub struct HandoffContext {
    pub registry: Arc<HandoffRegistry>,
    pub token: String,
    pub instance_id: String,
    pub bind_host: String,
    pub port: Arc<AtomicU16>,
    pub scheme: String,
    pub started_at: f64,
    /// Interval between `: keepalive` comments on an idle event stream.
    pub sse_keepalive: f64,
}

impl HandoffContext {
    pub fn new(bind_host: &str, port: u16, scheme: &str) -> Self {
        Self {
            registry: Arc::new(HandoffRegistry::default()),
            token: crate::util::random_token(32),
            instance_id: crate::util::random_hex_id(16),
            bind_host: bind_host.to_string(),
            port: Arc::new(AtomicU16::new(port)),
            scheme: scheme.to_string(),
            started_at: now_unix(),
            sse_keepalive: SSE_KEEPALIVE_SECONDS,
        }
    }

    /// Update the listening port once the socket is bound (port 0 picks a
    /// free port at bind time).
    pub fn set_port(&self, port: u16) {
        self.port.store(port, Ordering::SeqCst);
    }

    pub fn port(&self) -> u16 {
        self.port.load(Ordering::SeqCst)
    }

    fn bind_is_loopback(&self) -> bool {
        let host = self.bind_host.to_ascii_lowercase();
        LOOPBACK_HOSTS.contains(&host.as_str())
    }

    /// Parse the `Host` header and require a loopback host with our port.
    fn host_ok(&self, request: &Request) -> bool {
        let header = match request.header("host") {
            Some(value) => value.trim(),
            None => return false,
        };
        match parse_host_header(header) {
            Some((_host, Some(port))) => port == self.port(),
            _ => false,
        }
    }

    fn allowed_origins(&self) -> Vec<String> {
        let port = self.port();
        vec![
            format!("{}://127.0.0.1:{}", self.scheme, port),
            format!("{}://localhost:{}", self.scheme, port),
            format!("{}://[::1]:{}", self.scheme, port),
        ]
    }

    /// Reject browser requests that do not come from the app's own origin.
    fn same_origin_request(&self, request: &Request) -> bool {
        if !self.host_ok(request) {
            return false;
        }
        let site = request
            .header("sec-fetch-site")
            .unwrap_or("")
            .trim()
            .to_ascii_lowercase();
        if !site.is_empty() && site != "same-origin" && site != "none" {
            return false;
        }
        let allowed = self.allowed_origins();
        if let Some(origin) = request.header("origin").map(|o| o.trim()).filter(|o| !o.is_empty()) {
            let normalized = origin.trim_end_matches('/').to_ascii_lowercase();
            return allowed.contains(&normalized);
        }
        if let Some(referer) = request.header("referer").map(|r| r.trim()).filter(|r| !r.is_empty()) {
            let without_scheme = referer.split_once("://").map(|(s, rest)| (s.to_ascii_lowercase(), rest));
            if let Some((scheme, rest)) = without_scheme {
                let host = rest.split('/').next().unwrap_or("");
                return allowed.contains(&format!("{scheme}://{}", host.to_ascii_lowercase()));
            }
            return false;
        }
        true
    }

    fn bearer_ok(&self, request: &Request) -> bool {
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

    fn error_response(error: HandoffError) -> Response {
        let mut response = Response::json(
            error.status,
            &json!({"ok": false, "code": error.code, "error": error.message}),
        );
        response.headers.set("Cache-Control", "no-store");
        response.headers.set("X-Content-Type-Options", "nosniff");
        if error.status == 401 {
            response.headers.set("WWW-Authenticate", "Bearer realm=\"Formularly\"");
        }
        response
    }

    /// Handle a GET request when it targets the handoff API.
    pub fn handle_get(&self, request: &Request) -> Option<Response> {
        let path = request.path.as_str();
        if !path.starts_with(HANDOFF_API_PREFIX) {
            return None;
        }
        Some(match self.dispatch_get(request) {
            Ok(response) => response,
            Err(error) => Self::error_response(error),
        })
    }

    /// Handle a POST request when it targets the handoff API.
    pub fn handle_post(&self, request: &Request) -> Option<Response> {
        let path = request.path.as_str();
        if !path.starts_with(HANDOFF_API_PREFIX) {
            return None;
        }
        Some(match self.dispatch_post(request) {
            Ok(response) => response,
            Err(error) => Self::error_response(error),
        })
    }

    fn json_response(status: u16, value: &Value) -> Response {
        let mut response = Response::json(status, value);
        response.headers.set("Cache-Control", "no-store");
        response.headers.set("X-Content-Type-Options", "nosniff");
        response
    }

    fn dispatch_get(&self, request: &Request) -> Result<Response, HandoffError> {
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
        if path == format!("{HANDOFF_API_PREFIX}ping") {
            return Ok(Self::json_response(
                200,
                &json!({
                    "ok": true,
                    "name": "Formularly",
                    "version": formularly_core::PRODUCT_VERSION,
                    "instance_id": self.instance_id,
                    "pid": std::process::id(),
                    "handoff": 1,
                    "pending": self.registry.pending_count(),
                    "subscribers": self.registry.subscriber_count(),
                }),
            ));
        }
        if path == format!("{HANDOFF_API_PREFIX}events") {
            if !self.same_origin_request(request) {
                return Err(HandoffError::new(
                    "forbidden_origin",
                    "Cross-origin requests are not allowed",
                    403,
                ));
            }
            let client_param = request.query_get("client");
            let (client_id, rx) = self.registry.subscribe(client_param.as_deref())?;
            let pending = self.registry.pending_count();
            let instance_id = self.instance_id.clone();
            let registry = Arc::clone(&self.registry);
            let keepalive = self.sse_keepalive;
            let mut response = Response::stream(200, "text/event-stream; charset=utf-8", move |writer| {
                let hello = json!({
                    "type": "hello",
                    "client_id": client_id,
                    "instance_id": instance_id,
                    "pending": pending,
                });
                if write_sse(writer, &hello).is_err() {
                    registry.unsubscribe(&client_id);
                    return;
                }
                let mut last_write = Instant::now();
                loop {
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
                registry.unsubscribe(&client_id);
            });
            response.headers.set("Cache-Control", "no-store");
            response.headers.set("X-Content-Type-Options", "nosniff");
            response.headers.set("Connection", "close");
            return Ok(response);
        }
        if path == format!("{HANDOFF_API_PREFIX}session") {
            if !self.same_origin_request(request) {
                return Err(HandoffError::new(
                    "forbidden_origin",
                    "Cross-origin requests are not allowed",
                    403,
                ));
            }
            return Ok(Self::json_response(
                200,
                &json!({
                    "ok": true,
                    "token": self.token,
                    "instance_id": self.instance_id,
                    "pid": std::process::id(),
                    "port": self.port(),
                }),
            ));
        }
        if let Some(rest) = path.strip_prefix(&format!("{HANDOFF_API_PREFIX}requests/")) {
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
                    for (k, v) in doc {
                        payload.insert(k, v);
                    }
                }
                return Ok(Self::json_response(200, &Value::Object(payload)));
            }
        }
        Err(HandoffError::new("unknown_endpoint", "Unknown handoff endpoint", 404))
    }

    fn dispatch_post(&self, request: &Request) -> Result<Response, HandoffError> {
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
        if path == format!("{HANDOFF_API_PREFIX}open") {
            for key in TOKEN_QUERY_KEYS {
                if crate::util::parse_query(&request.query).iter().any(|(k, _)| k == key) {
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
                _ => return Err(HandoffError::bad("invalid_request_id", "Field 'request_id' must be 32 hexadecimal characters")),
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
            )?;
            let window_url = format!(
                "{}://127.0.0.1:{}/?handoff={}",
                self.scheme,
                self.port(),
                record.id
            );
            return Ok(Self::json_response(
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
        if path == format!("{HANDOFF_API_PREFIX}activity") {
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
            let known = match map.get("client_id").and_then(|v| v.as_str()) {
                Some(id) if is_hex_id(id) => self.registry.touch(id, None).unwrap_or(false),
                _ => false,
            };
            return Ok(Self::json_response(200, &json!({"ok": true, "known": known})));
        }
        if let Some(rest) = path.strip_prefix(&format!("{HANDOFF_API_PREFIX}requests/")) {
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
                return Ok(Self::json_response(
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

fn read_json_body(request: &Request, limit: usize) -> Result<Value, HandoffError> {
    if request.header("content-length").is_none() && request.body.is_empty() {
        return Err(HandoffError::new(
            "length_required",
            "Content-Length header is required",
            411,
        ));
    }
    if let Some(raw) = request.header("content-length") {
        if raw.trim().parse::<usize>().is_err() {
            return Err(HandoffError::bad(
                "invalid_content_length",
                "Invalid Content-Length header",
            ));
        }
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
    std::str::from_utf8(&request.body)
        .map_err(|_| HandoffError::bad("invalid_json", "Invalid JSON body: not valid UTF-8"))?;
    serde_json::from_slice::<Value>(&request.body)
        .map_err(|err| HandoffError::bad("invalid_json", format!("Invalid JSON body: {err}")))
}

/// Parse a `Host` header value into `(hostname, port)`; only loopback hosts
/// are accepted.
pub fn parse_host_header(value: &str) -> Option<(String, Option<u16>)> {
    let value = value.trim();
    if value.is_empty() {
        return None;
    }
    let (host, port_text) = if value.starts_with('[') {
        let end = value.find(']')?;
        if end == 0 {
            return None;
        }
        let host = value[1..end].to_ascii_lowercase();
        let rest = &value[end + 1..];
        if let Some(port) = rest.strip_prefix(':') {
            (host, port.to_string())
        } else if rest.is_empty() {
            (host, String::new())
        } else {
            return None;
        }
    } else {
        if value.matches(':').count() > 1 {
            return None;
        }
        match value.split_once(':') {
            Some((host, port)) => (host.to_ascii_lowercase(), port.to_string()),
            None => (value.to_ascii_lowercase(), String::new()),
        }
    };
    if !LOOPBACK_HOSTS.contains(&host.as_str()) {
        return None;
    }
    if port_text.is_empty() {
        return Some((host, None));
    }
    let port: u16 = port_text.parse().ok()?;
    Some((host, Some(port)))
}

/// Send one open request to a running instance identified by its state file
/// (used by the OS protocol handler).
pub fn send_open_request(
    state: &InstanceState,
    request: &Value,
    timeout: Duration,
) -> Result<Value, HandoffError> {
    let addr = format!(
        "{}:{}",
        if state.host.contains(':') && !state.host.starts_with('[') {
            format!("[{}]", state.host)
        } else {
            state.host.clone()
        },
        state.port
    );
    let body = serde_json::to_vec(request).unwrap_or_default();
    let parsed: std::net::SocketAddr = addr
        .parse()
        .map_err(|err| HandoffError::new("invalid_state_file", format!("Bad instance address: {err}"), 500))?;
    use std::io::{Read, Write};
    let mut stream = std::net::TcpStream::connect_timeout(&parsed, timeout)
        .map_err(|err| HandoffError::new("instance_unreachable", format!("Cannot reach Formularly: {err}"), 503))?;
    stream
        .set_read_timeout(Some(timeout))
        .map_err(|err| HandoffError::new("instance_unreachable", err.to_string(), 503))?;
    let head = format!(
        "POST /api/handoff/open HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nAuthorization: Bearer {}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        state.port,
        state.token,
        body.len()
    );
    stream
        .write_all(head.as_bytes())
        .and_then(|_| stream.write_all(&body))
        .map_err(|err| HandoffError::new("instance_unreachable", format!("Cannot reach Formularly: {err}"), 503))?;
    let mut raw = Vec::new();
    stream
        .read_to_end(&mut raw)
        .map_err(|err| HandoffError::new("instance_unreachable", format!("Cannot reach Formularly: {err}"), 503))?;
    let text = String::from_utf8_lossy(&raw);
    let (_, body_text) = text
        .split_once("\r\n\r\n")
        .ok_or_else(|| HandoffError::new("instance_unreachable", "Malformed response from Formularly", 503))?;
    serde_json::from_str(body_text)
        .map_err(|err| HandoffError::new("instance_unreachable", format!("Malformed response from Formularly: {err}"), 503))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("formularly-handoff-{tag}-{}", crate::util::random_hex_id(6)));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn write_doc(dir: &Path, name: &str, text: &str) -> PathBuf {
        let path = dir.join(name);
        std::fs::write(&path, text).unwrap();
        path
    }

    fn file_url(path: &Path) -> String {
        let text = path.display().to_string();
        if cfg!(windows) {
            format!("file:///{}", text.replace('\\', "/"))
        } else {
            format!("file://{text}")
        }
    }

    #[test]
    fn document_validation_rules() {
        let dir = temp_dir("docs");
        let doc = write_doc(&dir, "note.eqe", "{\"latex\":\"x^2\"}");
        assert_eq!(validate_document_path(doc.to_str().unwrap(), false, None).unwrap(), doc.canonicalize().unwrap());
        let url = file_url(&doc);
        assert_eq!(validate_document_path(&url, false, None).unwrap(), doc.canonicalize().unwrap());
        // The plain `file://<path>` form also resolves on Unix; on Windows the
        // path starts with a drive letter, which is accepted as local too.
        let plain = format!("file://{}", doc.display().to_string().replace('\\', "/"));
        assert_eq!(validate_document_path(&plain, false, None).unwrap(), doc.canonicalize().unwrap());

        assert_eq!(validate_document_path("relative.eqe", false, None).unwrap_err().code, "relative_path");
        let missing = dir.join("missing.eqe");
        assert_eq!(validate_document_path(missing.to_str().unwrap(), false, None).unwrap_err().code, "file_not_found");
        let exe = write_doc(&dir, "bad.exe", "x");
        assert_eq!(validate_document_path(exe.to_str().unwrap(), false, None).unwrap_err().status, 415);
        assert_eq!(validate_document_path(dir.to_str().unwrap(), false, None).unwrap_err().code, "not_a_file");
        assert_eq!(validate_document_path("", false, None).unwrap_err().code, "invalid_path");
        assert_eq!(validate_document_path("a\nb", false, None).unwrap_err().code, "invalid_path");
        let remote = "file://remote-host/share/x.eqe";
        assert_eq!(validate_document_path(remote, false, None).unwrap_err().code, "invalid_path");
        assert_eq!(document_format("a.eqe"), "eqe");
        assert_eq!(document_format("a.json"), "eqe");
        assert_eq!(document_format("a.mml"), "mathml");
        assert_eq!(document_format("a.tex"), "latex");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn file_urls_decode_local_paths_for_both_path_styles() {
        // Windows drive letters are local in the three-slash and two-slash forms.
        assert_eq!(decode_file_url("//C:/Users/me/note.eqe", true).unwrap(), "C:/Users/me/note.eqe");
        assert_eq!(decode_file_url("/C:/Users/me/note.eqe", true).unwrap(), "C:/Users/me/note.eqe");
        assert_eq!(decode_file_url("//c:/a%20b/note.eqe", true).unwrap(), "c:/a b/note.eqe");
        // Unix paths stay absolute and localhost is accepted.
        assert_eq!(decode_file_url("/home/me/note.eqe", false).unwrap(), "/home/me/note.eqe");
        assert_eq!(decode_file_url("localhost/home/me/note.eqe", false).unwrap(), "/home/me/note.eqe");
        assert_eq!(decode_file_url("localhost/C:/Users/me/note.eqe", true).unwrap(), "C:/Users/me/note.eqe");
        // Remote hosts and query/fragment suffixes are refused.
        assert_eq!(decode_file_url("remote-host/share/x.eqe", false).unwrap_err().code, "invalid_path");
        assert_eq!(decode_file_url("remote-host/share/x.eqe", true).unwrap_err().code, "invalid_path");
        assert_eq!(decode_file_url("/home/me/x.eqe?raw=1", false).unwrap_err().code, "invalid_path");
        assert_eq!(decode_file_url("/home/me/x.eqe#part", false).unwrap_err().code, "invalid_path");
        assert_eq!(decode_file_url("/", false).unwrap_err().code, "invalid_path");
    }

    #[test]
    fn read_document_strips_bom_and_hashes_bytes() {
        let dir = temp_dir("read");
        let path = dir.join("bom.txt");
        std::fs::write(&path, "\u{feff}x=1".as_bytes()).unwrap();
        let (text, digest, size) = read_document(&path).unwrap();
        assert_eq!(text, "x=1");
        assert_eq!(size, 6);
        assert_eq!(digest.len(), 64);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn handoff_url_parse_and_build() {
        let dir = temp_dir("url");
        let doc = write_doc(&dir, "a b.tex", "x^2");
        let url = build_handoff_url(doc.to_str().unwrap(), "window", "word", "My title", "edit").unwrap();
        assert!(url.starts_with("formularly://edit?file="));
        let parsed = parse_handoff_url(&url, None, None).unwrap();
        assert_eq!(parsed.action, "edit");
        assert_eq!(parsed.mode, "window");
        assert_eq!(parsed.title, "My title");
        assert_eq!(parsed.origin, "word");
        assert_eq!(parsed.path, doc.canonicalize().unwrap());
        assert_eq!(parse_handoff_url(&url, None, Some("window")).unwrap().mode, "window");
        assert!(parse_handoff_url("formularly://nope?file=x", None, None).is_err());
        assert!(parse_handoff_url("https://example.com/x", None, None).is_err());
        assert!(parse_handoff_url(&url.replace("mode=window", "mode=full"), None, None).is_err());
        assert!(parse_handoff_url(&url.replace("mode=window", "mode=window&mode=window"), None, None).is_err());
        assert!(parse_handoff_url(&format!("{url}&extra=1"), None, None).is_err());
        assert!(build_handoff_url("x", "full", "", "", "edit").is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn registry_submit_get_ack_and_limits() {
        let dir = temp_dir("registry");
        let doc = write_doc(&dir, "eq.tex", "\\frac{1}{2}");
        let registry = HandoffRegistry::new(600.0, 900.0);
        let now = 1_700_000_000.0;
        let id = "a".repeat(32);
        let (record, delivered, client) = registry
            .submit(&doc, "window", "", "", &id, &json!(now), Some(now))
            .unwrap();
        assert_eq!(delivered, 0);
        assert_eq!(client, None);
        assert_eq!(record.id, id);
        assert_eq!(record.format, "latex");
        assert_eq!(record.title, "eq");
        assert!(registry.get(&id, Some(now + 1.0)).is_ok());
        // Replay of the same request id is rejected.
        let replay = registry.submit(&doc, "panel", "", "", &id, &json!(now), Some(now)).unwrap_err();
        assert_eq!((replay.code.as_str(), replay.status), ("replayed_request", 409));
        // Stale timestamps and bad ids are rejected.
        assert_eq!(
            registry
                .submit(&doc, "panel", "", "", &"b".repeat(32), &json!(now - 1000.0), Some(now))
                .unwrap_err()
                .code,
            "request_expired"
        );
        assert_eq!(
            registry
                .submit(&doc, "panel", "", "", "nothex", &json!(now), Some(now))
                .unwrap_err()
                .code,
            "invalid_request_id"
        );
        assert!(registry.ack(&id).unwrap());
        assert!(!registry.ack(&id).unwrap());
        // Expired records disappear.
        let id2 = "c".repeat(32);
        registry.submit(&doc, "window", "", "", &id2, &json!(now), Some(now)).unwrap();
        assert_eq!(registry.get(&id2, Some(now + 601.0)).unwrap_err().status, 404);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn panel_delivery_targets_most_recently_active_window() {
        let dir = temp_dir("panel");
        let doc = write_doc(&dir, "eq.tex", "x");
        let registry = HandoffRegistry::new(600.0, 900.0);
        let now = crate::util::now_unix();
        let (client_a, rx_a) = registry.subscribe(Some(&"1".repeat(32))).unwrap();
        let (_client_b, rx_b) = registry.subscribe(Some(&"2".repeat(32))).unwrap();
        assert_eq!(registry.subscriber_count(), 2);
        // Make window A the most recently active one.
        assert!(registry.touch(&client_a, Some(now + 5.0)).unwrap());
        let id = "d".repeat(32);
        let (_, delivered, target) = registry
            .submit(&doc, "panel", "", "", &id, &json!(now), Some(now + 10.0))
            .unwrap();
        assert_eq!(delivered, 1);
        assert_eq!(target.as_deref(), Some(client_a.as_str()));
        let event = rx_a.try_recv().unwrap();
        assert_eq!(event["type"], "open");
        assert_eq!(event["request"]["id"], id);
        assert_eq!(event["url"], format!("/?handoff={id}"));
        assert!(rx_b.try_recv().is_err());
        // Activity for an unknown client is reported as not known.
        assert!(!registry.touch(&"f".repeat(32), None).unwrap());
        // Window mode never delivers.
        let id2 = "e".repeat(32);
        let (_, delivered2, target2) = registry
            .submit(&doc, "window", "", "", &id2, &json!(now), Some(now + 11.0))
            .unwrap();
        assert_eq!((delivered2, target2), (0, None));
        registry.unsubscribe(&client_a);
        assert_eq!(registry.subscriber_count(), 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn instance_state_round_trip() {
        let dir = temp_dir("state");
        let state = write_instance_state("inst1", "127.0.0.1", 8077, "http", "tok", 123.5, Some(&dir)).unwrap();
        let loaded = read_instance_state(Some(&dir)).unwrap().unwrap();
        assert_eq!(loaded, state);
        assert_eq!(loaded.base_url(), "http://127.0.0.1:8077");
        assert_eq!(loaded.version, formularly_core::PRODUCT_VERSION);
        assert!(remove_instance_state(&state, Some(&dir)));
        assert!(read_instance_state(Some(&dir)).unwrap().is_none());
        // A state file with a different token or instance id is left alone.
        let state = write_instance_state("inst2", "127.0.0.1", 8077, "http", "tok2", 1.0, Some(&dir)).unwrap();
        let other = InstanceState {
            instance_id: "other".into(),
            ..state.clone()
        };
        assert!(!remove_instance_state(&other, Some(&dir)));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn host_header_parser() {
        assert_eq!(parse_host_header("localhost:8000"), Some(("localhost".into(), Some(8000))));
        assert_eq!(parse_host_header("[::1]:8000"), Some(("::1".into(), Some(8000))));
        assert_eq!(parse_host_header("127.0.0.1"), Some(("127.0.0.1".into(), None)));
        assert_eq!(parse_host_header("evil.example:8000"), None);
        assert_eq!(parse_host_header("127.0.0.1:abc"), None);
        assert_eq!(parse_host_header(""), None);
    }
}
