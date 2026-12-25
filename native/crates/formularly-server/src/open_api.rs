//! Local HTTP API for opening Formularly equations (`/api/open/*`).
//!
//! Routes:
//!
//! * `POST /api/open/request` — mint a signed token for an equation and
//!   return its `formularly://` and web URLs.
//! * `POST /api/open/launch` — mint a token, forward it to a running
//!   Formularly instance over single-instance IPC, or leave it pending.
//! * `POST /api/open/consume` — exchange a token for the equation payload and
//!   make it the active equation (single use).
//! * `GET|POST /api/open/resolve` — inspect a token without consuming it.
//! * `GET|POST /api/open/active` — read or report the active equation.
//! * `GET|POST /api/open/mode` — read or persist the opening mode.
//! * `GET /api/open/pending`, `POST /api/open/pending/take`,
//!   `POST /api/open/pending/clear`, `POST /api/open/cancel`.
//! * `GET /api/open/health` — service status.
//!
//! Requests from a browser are accepted only from loopback hosts and from
//! origins matching the `allowedOrigins` setting (for example
//! `http://localhost:*`); command-line clients without an `Origin` header are
//! accepted as long as the `Host` header names a local address.

use crate::http::{Headers, Request, Response};
use crate::instance::{send_to_instance, InstanceError, PendingStore, ReplayGuard};
use crate::links::{build_protocol_url, build_web_url, host_header_allowed, is_loopback_host, origin_matches};
use crate::settings::{OpenSettings, SettingsError, SettingsStore};
use crate::tokens::{
    validate_document, validate_equation_id, validate_host, validate_rev, OpenToken,
    TokenCodec, TokenError, MAX_TTL_OPEN,
};
use crate::util::{now_unix, percent_decode, query_get};
use serde_json::{json, Map, Value};
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

pub const API_PREFIX: &str = "/api/open/";
pub const MAX_BODY_BYTES: usize = 2 * 1024 * 1024;
const MAX_PAYLOAD_BYTES: usize = 1024 * 1024;

/// A request error with a stable code and HTTP status.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BrokerError {
    pub code: String,
    pub message: String,
    pub status: u16,
}

impl BrokerError {
    pub fn new(code: &str, message: impl Into<String>, status: u16) -> Self {
        Self {
            code: code.to_string(),
            message: message.into(),
            status,
        }
    }
}

impl std::fmt::Display for BrokerError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for BrokerError {}

impl From<TokenError> for BrokerError {
    fn from(err: TokenError) -> Self {
        let status = err.status();
        BrokerError {
            code: err.code.to_string(),
            message: err.message,
            status,
        }
    }
}

impl From<SettingsError> for BrokerError {
    fn from(err: SettingsError) -> Self {
        BrokerError::new("settings_error", err.message, 500)
    }
}

impl From<InstanceError> for BrokerError {
    fn from(err: InstanceError) -> Self {
        match err {
            InstanceError::Timeout => BrokerError::new("instance_timeout", err.to_string(), 504),
            other => BrokerError::new("instance_error", other.to_string(), 503),
        }
    }
}

impl From<crate::instance::ReplayError> for BrokerError {
    fn from(err: crate::instance::ReplayError) -> Self {
        match err {
            crate::instance::ReplayError::Busy => BrokerError::new("replay_busy", err.to_string(), 503),
            crate::instance::ReplayError::Unavailable(message) => {
                BrokerError::new("replay_unavailable", message, 503)
            }
        }
    }
}

/// Fields of an open request, shared by `/api/open/request`, `/api/open/launch`
/// and the instance IPC handler.
#[derive(Debug, Clone, Default)]
pub struct OpenRequest {
    pub equation_id: Option<String>,
    pub document: Option<String>,
    pub rev: Option<i64>,
    pub mode: Option<String>,
    pub host: String,
    pub action: String,
    pub source: String,
    pub payload: Option<Value>,
    pub ttl: Option<i64>,
    pub web_base: Option<String>,
    pub persist: bool,
}

impl OpenRequest {
    /// Parse the JSON body of `/api/open/request` or `/api/open/launch`.
    pub fn from_json(data: &Value, default_host: &str, default_source: &str) -> Result<OpenRequest, BrokerError> {
        let map = match data.as_object() {
            Some(map) => map,
            None => return Err(BrokerError::new("bad_request", "Request body must be a JSON object", 400)),
        };
        let equation_id = match map.get("equationId").or_else(|| map.get("id")) {
            None | Some(Value::Null) => {
                return Err(BrokerError::new("missing_equation_id", "equationId is required", 400))
            }
            Some(Value::String(s)) => Some(s.clone()),
            Some(_) => {
                return Err(BrokerError::new(
                    "invalid_field",
                    "Equation id must be a string",
                    400,
                ))
            }
        };
        let document = match map.get("document").or_else(|| map.get("doc")) {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) => Some(s.clone()),
            Some(_) => {
                return Err(BrokerError::new(
                    "invalid_field",
                    "Document path must be a string",
                    400,
                ))
            }
        };
        let rev = match map.get("rev") {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) => {
                let trimmed = s.trim();
                if trimmed.is_empty() {
                    None
                } else if let Ok(v) = trimmed.parse::<i64>() {
                    Some(v)
                } else {
                    return Err(BrokerError::new("invalid_field", "Revision must be an integer", 400));
                }
            }
            Some(Value::Number(n)) => match n.as_i64() {
                Some(v) => Some(v),
                None => return Err(BrokerError::new("invalid_field", "Revision must be an integer", 400)),
            },
            Some(_) => return Err(BrokerError::new("invalid_field", "Revision must be an integer", 400)),
        };
        let mode = match map.get("mode") {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) => Some(s.clone()),
            Some(_) => return Err(BrokerError::new("invalid_mode", "Mode must be 'panel', 'window' or 'auto'", 400)),
        };
        let host = match map.get("host") {
            None | Some(Value::Null) => default_host.to_string(),
            Some(Value::String(s)) => s.clone(),
            Some(_) => return Err(BrokerError::new("invalid_field", "Host tag is not valid", 400)),
        };
        let action = match map.get("action") {
            None | Some(Value::Null) => "open".to_string(),
            Some(Value::String(s)) => s.clone(),
            Some(_) => return Err(BrokerError::new("invalid_action", "Action must be 'open' or 'edit'", 400)),
        };
        let source = match map.get("source") {
            None | Some(Value::Null) => default_source.to_string(),
            Some(Value::String(s)) => s.clone(),
            Some(_) => return Err(BrokerError::new("invalid_field", "Source tag is too long", 400)),
        };
        let payload = match map.get("payload") {
            None | Some(Value::Null) => None,
            Some(value) => {
                if !value.is_object() {
                    return Err(BrokerError::new("invalid_payload", "Payload must be a JSON object", 400));
                }
                let encoded = serde_json::to_vec(value).unwrap_or_default();
                if encoded.len() > MAX_PAYLOAD_BYTES {
                    return Err(BrokerError::new("payload_too_large", "Payload exceeds the 1 MiB limit", 413));
                }
                Some(value.clone())
            }
        };
        let ttl = match map.get("ttl") {
            None | Some(Value::Null) => None,
            Some(Value::Number(n)) => match n.as_i64() {
                Some(v) => Some(v),
                None => return Err(BrokerError::new("invalid_ttl", "Token lifetime must be an integer", 400)),
            },
            Some(_) => return Err(BrokerError::new("invalid_ttl", "Token lifetime must be an integer", 400)),
        };
        let web_base = match map.get("webBase").or_else(|| map.get("web_base")) {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) => Some(s.clone()),
            Some(_) => return Err(BrokerError::new("invalid_field", "Base URL must be a string", 400)),
        };
        Ok(OpenRequest {
            equation_id,
            document,
            rev,
            mode,
            host,
            action,
            source,
            payload,
            ttl,
            web_base,
            persist: false,
        })
    }
}

struct BrokerInner {
    pending: std::collections::HashMap<String, Value>,
    active: Option<Value>,
}

/// Coordinates open requests, one-time tokens and the active editor state.
pub struct OpenBroker {
    codec: Mutex<Option<Arc<TokenCodec>>>,
    key_path: Option<PathBuf>,
    pub settings_store: Arc<SettingsStore>,
    pub replay_guard: ReplayGuard,
    pub pending_store: PendingStore,
    inner: Mutex<BrokerInner>,
}

impl OpenBroker {
    pub fn new(
        codec: Option<TokenCodec>,
        settings_store: SettingsStore,
        replay_guard: ReplayGuard,
        pending_store: PendingStore,
    ) -> Self {
        Self {
            codec: Mutex::new(codec.map(Arc::new)),
            key_path: None,
            settings_store: Arc::new(settings_store),
            replay_guard,
            pending_store,
            inner: Mutex::new(BrokerInner {
                pending: std::collections::HashMap::new(),
                active: None,
            }),
        }
    }

    /// A broker whose settings, signing key, replay guard and pending store
    /// live under the given directories (useful for portable installs and
    /// tests).
    pub fn isolated(config_dir: PathBuf, runtime_dir: PathBuf) -> Self {
        let settings_store = SettingsStore::new(Some(config_dir.join("settings.json")));
        let key_path = config_dir.join("open-token.key");
        let replay_guard = ReplayGuard::new(Some(runtime_dir.join("consumed.json")));
        let pending_store = PendingStore::new(Some(runtime_dir.join("pending.json")));
        Self {
            codec: Mutex::new(None),
            key_path: Some(key_path),
            settings_store: Arc::new(settings_store),
            replay_guard,
            pending_store,
            inner: Mutex::new(BrokerInner {
                pending: std::collections::HashMap::new(),
                active: None,
            }),
        }
    }

    /// Choose where the signing key is read from (or created).
    pub fn set_key_path(&mut self, path: PathBuf) {
        self.key_path = Some(path);
    }

    /// Path of the signing key file, if one was configured.
    pub fn key_path(&self) -> Option<&PathBuf> {
        self.key_path.as_ref()
    }

    pub fn codec(&self) -> Result<Arc<TokenCodec>, BrokerError> {
        let mut guard = self.codec.lock().unwrap();
        if let Some(codec) = guard.as_ref() {
            return Ok(Arc::clone(codec));
        }
        let codec = TokenCodec::from_config(self.key_path.as_deref())?;
        let arc = Arc::new(codec);
        *guard = Some(Arc::clone(&arc));
        Ok(arc)
    }

    fn resolve_mode(&self, mode: Option<&str>) -> Result<String, BrokerError> {
        match mode {
            None | Some("") | Some("auto") => Ok(self.settings_store.load()?.open_mode),
            Some("panel") | Some("window") => Ok(mode.unwrap().to_string()),
            Some(_) => Err(BrokerError::new(
                "invalid_mode",
                "Mode must be 'panel', 'window' or 'auto'",
                400,
            )),
        }
    }

    fn prune_pending(&self, now: f64) {
        let mut inner = self.inner.lock().unwrap();
        let expired: Vec<String> = inner
            .pending
            .iter()
            .filter(|(_, record)| {
                record
                    .get("expiresAt")
                    .and_then(|v| v.as_f64())
                    .map(|exp| exp < now)
                    .unwrap_or(false)
            })
            .map(|(k, _)| k.clone())
            .collect();
        for key in expired {
            inner.pending.remove(&key);
        }
    }

    /// Mint a signed token for one equation and remember the pending request.
    pub fn request_open(&self, request: OpenRequest) -> Result<Value, BrokerError> {
        let eq_id = validate_equation_id(request.equation_id.as_deref())?;
        let doc = validate_document(request.document.as_deref())?;
        let rev_v = validate_rev(request.rev)?;
        let host_v = validate_host(Some(&request.host))?;
        if request.action != "open" && request.action != "edit" {
            return Err(BrokerError::new(
                "invalid_action",
                "Action must be 'open' or 'edit'",
                400,
            ));
        }
        if request.source.chars().count() > 64 {
            return Err(BrokerError::new("invalid_field", "Source tag is too long", 400));
        }
        let resolved_mode = self.resolve_mode(request.mode.as_deref())?;
        let settings = self.settings_store.load()?;
        let ttl_value = request.ttl.unwrap_or(settings.token_ttl);
        if !(1..=MAX_TTL_OPEN).contains(&ttl_value) {
            return Err(BrokerError::new(
                "invalid_ttl",
                "Token lifetime must be between 1 and 86400 seconds",
                400,
            ));
        }
        let codec = self.codec()?;
        let now = now_unix();
        let (compact, token) = codec.mint_open(
            &eq_id,
            doc.as_deref(),
            rev_v,
            &resolved_mode,
            &host_v,
            &request.action,
            Some(ttl_value),
            Some(now),
            None,
        )?;
        let base = request
            .web_base
            .clone()
            .unwrap_or_else(|| settings.web_base());
        let protocol_url = build_protocol_url(&compact, "open")?;
        let web_url = build_web_url(&compact, &base)?;
        let record = json!({
            "requestId": token.nonce,
            "token": compact,
            "equationId": eq_id,
            "document": doc,
            "rev": rev_v,
            "mode": resolved_mode,
            "host": host_v,
            "action": request.action,
            "source": if request.source.is_empty() { "link".to_string() } else { request.source.clone() },
            "payload": request.payload.clone(),
            "createdAt": now,
            "expiresAt": token.expires_at.map(|e| e as f64),
            "protocolUrl": protocol_url,
            "webUrl": web_url,
        });
        {
            let mut inner = self.inner.lock().unwrap();
            inner.pending.insert(token.nonce.clone(), record.clone());
        }
        self.prune_pending(now);
        if request.persist {
            let _ = self.pending_store.append(&record);
        }
        Ok(Self::public_request(&record))
    }

    fn public_request(record: &Value) -> Value {
        let expires = record.get("expiresAt").cloned().unwrap_or(Value::Null);
        let created = record.get("createdAt").and_then(|v| v.as_f64()).unwrap_or_else(now_unix);
        let expires_in = expires
            .as_f64()
            .map(|e| (e - created).max(0.0) as i64)
            .map(Value::from)
            .unwrap_or(Value::Null);
        json!({
            "ok": true,
            "requestId": record.get("requestId").cloned().unwrap_or(Value::Null),
            "token": record.get("token").cloned().unwrap_or(Value::Null),
            "url": record.get("protocolUrl").cloned().unwrap_or(Value::Null),
            "webUrl": record.get("webUrl").cloned().unwrap_or(Value::Null),
            "equationId": record.get("equationId").cloned().unwrap_or(Value::Null),
            "document": record.get("document").cloned().unwrap_or(Value::Null),
            "rev": record.get("rev").cloned().unwrap_or(Value::Null),
            "mode": record.get("mode").cloned().unwrap_or(Value::Null),
            "host": record.get("host").cloned().unwrap_or(Value::Null),
            "action": record.get("action").cloned().unwrap_or(Value::Null),
            "source": record.get("source").cloned().unwrap_or(Value::Null),
            "createdAt": created,
            "expiresAt": expires,
            "expiresIn": expires_in,
            "hasPayload": !matches!(record.get("payload"), None | Some(Value::Null)),
        })
    }

    fn verify(&self, token: &str, check_expiry: bool) -> Result<OpenToken, BrokerError> {
        Ok(self.codec()?.verify(token, None, check_expiry)?)
    }

    /// Exchange a token for its payload and make it the active equation.
    pub fn consume(&self, token: &str, expect_equation_id: Option<&str>) -> Result<Value, BrokerError> {
        let current = now_unix();
        let parsed = self.verify(token, true)?;
        if let Some(expect) = expect_equation_id {
            let expect = validate_equation_id(Some(expect))?;
            if parsed.equation_id != expect {
                return Err(BrokerError::new(
                    "equation_mismatch",
                    "Token belongs to a different equation",
                    409,
                ));
            }
        }
        if !self
            .replay_guard
            .check_and_mark(&parsed.nonce, parsed.expires_at, Some(current))?
        {
            return Err(BrokerError::new(
                "already_consumed",
                "This open link has already been used",
                410,
            ));
        }
        let record = {
            let mut inner = self.inner.lock().unwrap();
            let record = inner.pending.remove(&parsed.nonce);
            record
        };
        let record = match record {
            Some(record) => {
                let _ = self.pending_store.remove_token(token);
                Some(record)
            }
            None => self.pending_store.pop_token(token).ok().flatten(),
        };
        let payload = record
            .as_ref()
            .and_then(|r| r.get("payload"))
            .cloned()
            .unwrap_or(Value::Null);
        let document = parsed
            .document
            .clone()
            .or_else(|| record.as_ref().and_then(|r| r.get("document").and_then(|v| v.as_str()).map(String::from)));
        let rev = parsed.rev.or_else(|| {
            record
                .as_ref()
                .and_then(|r| r.get("rev").and_then(|v| v.as_i64()))
        });
        let source = record
            .as_ref()
            .and_then(|r| r.get("source").and_then(|v| v.as_str()).map(String::from))
            .unwrap_or_else(|| parsed.host.clone());
        let active = json!({
            "equationId": parsed.equation_id,
            "document": document,
            "rev": rev,
            "mode": parsed.mode,
            "host": parsed.host,
            "action": parsed.action,
            "source": source,
            "requestId": parsed.nonce,
            "openedAt": current,
        });
        {
            let mut inner = self.inner.lock().unwrap();
            inner.active = Some(active.clone());
        }
        let mut result = match active.as_object() {
            Some(map) => map.clone(),
            None => Map::new(),
        };
        result.insert("ok".into(), Value::Bool(true));
        result.insert("payload".into(), payload);
        result.insert("wasPending".into(), Value::Bool(record.is_some()));
        Ok(Value::Object(result))
    }

    /// Inspect a token without consuming it.
    pub fn resolve(&self, token: &str) -> Result<Value, BrokerError> {
        let current = now_unix();
        let parsed = self.verify(token, true)?;
        let consumed = self.replay_guard.is_consumed(&parsed.nonce)?;
        let record = {
            let inner = self.inner.lock().unwrap();
            inner.pending.get(&parsed.nonce).cloned()
        };
        let document = parsed
            .document
            .clone()
            .or_else(|| record.as_ref().and_then(|r| r.get("document").and_then(|v| v.as_str()).map(String::from)));
        let rev = parsed.rev.or_else(|| {
            record
                .as_ref()
                .and_then(|r| r.get("rev").and_then(|v| v.as_i64()))
        });
        Ok(json!({
            "ok": true,
            "valid": true,
            "consumed": consumed,
            "pending": record.is_some(),
            "equationId": parsed.equation_id,
            "document": document,
            "rev": rev,
            "mode": parsed.mode,
            "host": parsed.host,
            "action": parsed.action,
            "issuedAt": parsed.issued_at,
            "expiresAt": parsed.expires_at,
            "expiresIn": parsed.expires_at.map(|e| (e - current as i64).max(0)),
            "requestId": parsed.nonce,
        }))
    }

    /// Cancel a pending token and mark it spent so it cannot be used later.
    pub fn cancel(&self, token: &str) -> Result<Value, BrokerError> {
        let current = now_unix();
        let parsed = self.verify(token, false)?;
        let removed = {
            let mut inner = self.inner.lock().unwrap();
            inner.pending.remove(&parsed.nonce).is_some()
        };
        let file_removed = self.pending_store.remove_token(token).unwrap_or(false);
        let newly_spent = self
            .replay_guard
            .check_and_mark(&parsed.nonce, parsed.expires_at, Some(current))?;
        Ok(json!({
            "ok": true,
            "cancelled": removed || file_removed || newly_spent,
            "alreadyConsumed": !newly_spent && !removed && !file_removed,
            "requestId": parsed.nonce,
        }))
    }

    pub fn active(&self) -> Result<Value, BrokerError> {
        let inner = self.inner.lock().unwrap();
        Ok(json!({
            "ok": true,
            "active": inner.active.clone().unwrap_or(Value::Null),
            "openMode": self.settings_store.get_open_mode()?,
        }))
    }

    pub fn set_active(
        &self,
        equation_id: Option<&str>,
        document: Option<&str>,
        rev: Option<i64>,
        mode: Option<&str>,
        window_id: Option<&str>,
    ) -> Result<Value, BrokerError> {
        let eq_id = validate_equation_id(equation_id)?;
        let doc = validate_document(document)?;
        let rev_v = validate_rev(rev)?;
        let resolved = self.resolve_mode(mode)?;
        let current = now_unix();
        let window = window_id.filter(|w| w.chars().count() <= 64).map(|w| Value::String(w.to_string())).unwrap_or(Value::Null);
        let active = json!({
            "equationId": eq_id,
            "document": doc,
            "rev": rev_v,
            "mode": resolved,
            "windowId": window,
            "updatedAt": current,
        });
        {
            let mut inner = self.inner.lock().unwrap();
            inner.active = Some(active.clone());
        }
        Ok(json!({"ok": true, "active": active}))
    }

    pub fn clear_active(&self) -> Result<Value, BrokerError> {
        let mut inner = self.inner.lock().unwrap();
        inner.active = None;
        Ok(json!({"ok": true, "active": null}))
    }

    pub fn file_pending(&self) -> Result<Vec<Value>, BrokerError> {
        self.pending_store
            .list()
            .map_err(|err| BrokerError::new("instance_error", err.to_string(), 500))
    }

    pub fn take_file_pending(&self) -> Result<Vec<Value>, BrokerError> {
        self.pending_store
            .take()
            .map_err(|err| BrokerError::new("instance_error", err.to_string(), 500))
    }

    pub fn clear_file_pending(&self) -> Result<usize, BrokerError> {
        self.pending_store
            .clear()
            .map_err(|err| BrokerError::new("instance_error", err.to_string(), 500))
    }

    pub fn get_mode(&self) -> Result<Value, BrokerError> {
        Ok(json!({"ok": true, "openMode": self.settings_store.get_open_mode()?}))
    }

    pub fn set_mode(&self, mode: &str) -> Result<Value, BrokerError> {
        if mode != "panel" && mode != "window" {
            return Err(BrokerError::new(
                "invalid_mode",
                "Mode must be 'panel' or 'window'",
                400,
            ));
        }
        self.settings_store.set_open_mode(mode)?;
        Ok(json!({"ok": true, "openMode": mode}))
    }

    /// Handler for requests received by the single-instance listener.
    pub fn handle_instance_request(&self, request: &Value) -> Value {
        let action = request.get("action").and_then(|v| v.as_str()).unwrap_or("");
        let result = match action {
            "ping" => Ok(json!({"ok": true, "service": "formularly-open", "mode": self.settings_store.get_open_mode().unwrap_or_else(|_| "panel".into())})),
            "state" => self.active(),
            "focus" => Ok(json!({"ok": true, "focused": true})),
            "open" => {
                if let Some(token) = request.get("token").and_then(|v| v.as_str()).filter(|t| !t.is_empty()) {
                    self.consume(token, None).map(|mut result| {
                        if let Some(obj) = result.as_object_mut() {
                            obj.insert("focused".into(), Value::Bool(true));
                            if let Some(exclude) = request.get("excludeWindow") {
                                if !exclude.is_null() {
                                    obj.insert("excludeWindow".into(), exclude.clone());
                                }
                            }
                        }
                        result
                    })
                } else {
                    let payload = request
                        .get("payload")
                        .filter(|v| v.is_object())
                        .cloned()
                        .or_else(|| {
                            request.get("request").filter(|v| v.is_object()).and_then(|nested| {
                                if nested.get("equationId").is_some() || nested.get("id").is_some() {
                                    Some(nested.clone())
                                } else {
                                    None
                                }
                            })
                        });
                    match payload {
                        Some(payload) => {
                            let data = json!({
                                "equationId": payload.get("equationId").cloned().or_else(|| payload.get("id").cloned()).unwrap_or(Value::Null),
                                "document": payload.get("document").cloned().unwrap_or(Value::Null),
                                "rev": payload.get("rev").cloned().unwrap_or(Value::Null),
                                "mode": payload.get("mode").cloned().unwrap_or(Value::Null),
                                "host": payload.get("host").cloned().unwrap_or(Value::String("word".into())),
                                "action": payload.get("action").cloned().unwrap_or(Value::String("open".into())),
                                "source": payload.get("source").cloned().unwrap_or(Value::String("instance".into())),
                                "payload": payload.get("payload").cloned().unwrap_or(Value::Null),
                            });
                            Self::with_defaults(&data, "word", "instance")
                                .and_then(|mut req| {
                                    req.persist = false;
                                    self.request_open(req)
                                })
                                .and_then(|minted| {
                                    let token = minted["token"].as_str().unwrap_or("").to_string();
                                    self.consume(&token, None)
                                })
                                .map(|mut result| {
                                    if let Some(obj) = result.as_object_mut() {
                                        obj.insert("focused".into(), Value::Bool(true));
                                    }
                                    result
                                })
                        }
                        None => Err(BrokerError::new(
                            "bad_request",
                            "open request needs a token or equation metadata",
                            400,
                        )),
                    }
                }
            }
            "open_file" => match request.get("path").and_then(|v| v.as_str()).filter(|p| !p.trim().is_empty()) {
                Some(path) => Ok(json!({"ok": true, "path": path, "focused": true})),
                None => Err(BrokerError::new("invalid_field", "open_file needs a path", 400)),
            },
            "set_mode" => self.set_mode(request.get("mode").and_then(|v| v.as_str()).unwrap_or("")),
            other => Err(BrokerError::new(
                "unknown_action",
                format!("Unknown instance action '{other}'"),
                400,
            )),
        };
        match result {
            Ok(value) => value,
            Err(err) => json!({"ok": false, "code": err.code, "error": err.message}),
        }
    }

    fn with_defaults(data: &Value, default_host: &str, default_source: &str) -> Result<OpenRequest, BrokerError> {
        OpenRequest::from_json(data, default_host, default_source)
    }
}

/// HTTP glue for the open endpoints: CORS checks, body parsing and dispatch.
pub struct OpenApi {
    pub broker: OpenBroker,
    pub settings_store: Arc<SettingsStore>,
    pub on_open: Option<Arc<dyn Fn(&Value) + Send + Sync>>,
    pub launcher: Option<Arc<dyn Fn(&Value) -> Result<(), String> + Send + Sync>>,
    /// When true, `launch` forwards the token to a running instance over IPC.
    pub forward_to_instance: bool,
    pub instance_file: Option<PathBuf>,
    pub lock_file: Option<PathBuf>,
}

impl OpenApi {
    pub fn new(broker: OpenBroker) -> Self {
        let settings_store = Arc::clone(&broker.settings_store);
        Self {
            broker,
            settings_store,
            on_open: None,
            launcher: None,
            forward_to_instance: true,
            instance_file: None,
            lock_file: None,
        }
    }

    pub fn with_on_open(mut self, callback: Arc<dyn Fn(&Value) + Send + Sync>) -> Self {
        self.on_open = Some(callback);
        self
    }

    pub fn with_launcher(mut self, launcher: Arc<dyn Fn(&Value) -> Result<(), String> + Send + Sync>) -> Self {
        self.launcher = Some(launcher);
        self
    }

    /// Check the `Host` header, the peer address and the `Origin` header.
    pub fn request_allowed(&self, headers: &Headers, client_host: Option<&str>) -> (bool, String) {
        if let Some(host) = client_host {
            if !host.is_empty() && !is_loopback_host(host) {
                return (false, "Requests are accepted from the local machine only".into());
            }
        }
        let settings = self.settings_store.load().unwrap_or_default();
        if let Some(host_header) = headers.get("host") {
            if !host_header_allowed(host_header, &settings.host) {
                return (false, "Host header is not a local Formularly address".into());
            }
        }
        if let Some(origin) = headers.get("origin") {
            let origin = origin.trim();
            if !origin.is_empty() && !origin_matches(origin, &settings.allowed_origins) {
                return (false, "Origin is not allowed to call the local service".into());
            }
        }
        (true, String::new())
    }

    fn cors_headers(&self, headers: &Headers) -> Vec<(String, String)> {
        let origin = match headers.get("origin") {
            Some(o) if !o.trim().is_empty() => o.trim().to_string(),
            _ => return Vec::new(),
        };
        let settings = self.settings_store.load().unwrap_or_default();
        if !origin_matches(&origin, &settings.allowed_origins) {
            return Vec::new();
        }
        vec![
            ("Access-Control-Allow-Origin".into(), origin),
            ("Vary".into(), "Origin".into()),
            ("Access-Control-Allow-Methods".into(), "GET, POST, OPTIONS".into()),
            (
                "Access-Control-Allow-Headers".into(),
                "Content-Type, X-Formularly-Client".into(),
            ),
            ("Access-Control-Max-Age".into(), "600".into()),
        ]
    }

    fn respond_json(&self, status: u16, value: &Value, cors: &[(String, String)]) -> Response {
        let mut response = Response::json(status, value);
        response.headers.set("Cache-Control", "no-store");
        response.headers.set("X-Content-Type-Options", "nosniff");
        for (key, value) in cors {
            response.headers.set(key, value.clone());
        }
        response
    }

    /// Handle one `/api/open/*` HTTP request, including CORS preflight.
    pub fn dispatch(&self, request: &Request) -> Response {
        let cors = self.cors_headers(&request.headers);
        let peer = request.peer.map(|addr| addr.ip().to_string());
        let (allowed, reason) = self.request_allowed(&request.headers, peer.as_deref());
        if !allowed {
            return self.respond_json(
                403,
                &json!({"ok": false, "error": reason, "code": "forbidden"}),
                &cors,
            );
        }
        if request.method == "OPTIONS" {
            if cors.is_empty() {
                return self.respond_json(
                    403,
                    &json!({"ok": false, "error": "Origin is not allowed", "code": "origin_not_allowed"}),
                    &[],
                );
            }
            let mut response = Response::new(204);
            for (key, value) in &cors {
                response.headers.set(key, value.clone());
            }
            response.headers.set("Content-Length", "0");
            return response;
        }
        let body: Option<Value> = if request.method == "POST" {
            if request.body.len() > MAX_BODY_BYTES {
                return self.respond_json(
                    400,
                    &json!({"ok": false, "error": "Request body is too large", "code": "bad_request"}),
                    &cors,
                );
            }
            if request.body.is_empty() {
                Some(json!({}))
            } else {
                match serde_json::from_slice::<Value>(&request.body) {
                    Ok(value) if value.is_object() => Some(value),
                    Ok(_) => {
                        return self.respond_json(
                            400,
                            &json!({"ok": false, "error": "Request body must be a JSON object", "code": "bad_request"}),
                            &cors,
                        )
                    }
                    Err(err) => {
                        return self.respond_json(
                            400,
                            &json!({"ok": false, "error": format!("Invalid JSON body: {err}"), "code": "bad_request"}),
                            &cors,
                        )
                    }
                }
            }
        } else {
            None
        };
        let (status, payload) = match self.handle(&request.method, &request.target, body.as_ref()) {
            Ok(pair) => pair,
            Err(ParseFailure::BadRequest(message)) => (
                400,
                json!({"ok": false, "error": message, "code": "bad_request"}),
            ),
        };
        self.respond_json(status, &payload, &cors)
    }

    /// Route one request against the open API. `path` may include a query
    /// string.
    pub fn handle(&self, method: &str, path: &str, body: Option<&Value>) -> Result<(u16, Value), ParseFailure> {
        let (route, query) = match path.split_once('?') {
            Some((r, q)) => (r.to_string(), q.to_string()),
            None => (path.to_string(), String::new()),
        };
        let name = route
            .strip_prefix(API_PREFIX)
            .unwrap_or("")
            .trim_matches('/')
            .to_string();
        let empty = json!({});
        let data = body.unwrap_or(&empty);
        let result: Result<Value, BrokerError> = (|| {
            match (name.as_str(), method) {
                ("health", "GET") => {
                    let active = self.broker.active()?;
                    let pending = self.broker.file_pending()?.len();
                    Ok(json!({
                        "ok": true,
                        "service": "eqopen",
                        "version": formularly_core::PRODUCT_VERSION,
                        "openMode": active.get("openMode").cloned().unwrap_or(Value::Null),
                        "active": active.get("active").cloned().unwrap_or(Value::Null),
                        "pending": pending,
                    }))
                }
                ("request", "POST") => {
                    let request = OpenRequest::from_json(data, "web", "api")?;
                    self.broker.request_open(request)
                }
                ("consume", "POST") => {
                    let token = self.require_token(data.get("token"))?;
                    let result = self.broker.consume(&token, data.get("equationId").and_then(|v| v.as_str()))?;
                    if let Some(callback) = &self.on_open {
                        callback(&result);
                    }
                    Ok(result)
                }
                ("resolve", "GET") | ("resolve", "POST") => {
                    let raw = if method == "POST" {
                        data.get("token").and_then(|v| v.as_str()).map(String::from)
                    } else {
                        query_get(&query, "token")
                    };
                    let token = self.require_token(raw.as_deref().map(Value::from).as_ref())?;
                    self.broker.resolve(&token)
                }
                ("active", "GET") => self.broker.active(),
                ("active", "POST") => {
                    if data.get("clear").and_then(|v| v.as_bool()).unwrap_or(false) {
                        return self.broker.clear_active();
                    }
                    let eq_id = data
                        .get("equationId")
                        .or_else(|| data.get("id"))
                        .and_then(|v| v.as_str())
                        .map(String::from);
                    let document = data
                        .get("document")
                        .or_else(|| data.get("doc"))
                        .and_then(|v| v.as_str())
                        .map(String::from);
                    let rev = match data.get("rev") {
                        None | Some(Value::Null) => None,
                        Some(Value::String(s)) if s.trim().is_empty() => None,
                        Some(Value::String(s)) => Some(
                            s.trim()
                                .parse::<i64>()
                                .map_err(|_| BrokerError::new("invalid_field", "Revision must be an integer", 400))?,
                        ),
                        Some(Value::Number(n)) => Some(
                            n.as_i64()
                                .ok_or_else(|| BrokerError::new("invalid_field", "Revision must be an integer", 400))?,
                        ),
                        Some(_) => return Err(BrokerError::new("invalid_field", "Revision must be an integer", 400)),
                    };
                    let mode = data.get("mode").and_then(|v| v.as_str());
                    let window_id = data.get("windowId").and_then(|v| v.as_str());
                    self.broker.set_active(eq_id.as_deref(), document.as_deref(), rev, mode, window_id)
                }
                ("mode", "GET") => self.broker.get_mode(),
                ("mode", "POST") => {
                    let mode = data.get("mode").and_then(|v| v.as_str()).unwrap_or("");
                    self.broker.set_mode(mode)
                }
                ("pending", "GET") => Ok(json!({"ok": true, "pending": self.broker.file_pending()?})),
                ("pending/take", "POST") => Ok(json!({"ok": true, "taken": self.broker.take_file_pending()?})),
                ("pending/clear", "POST") => Ok(json!({"ok": true, "cleared": self.broker.clear_file_pending()?})),
                ("cancel", "POST") => {
                    let token = self.require_token(data.get("token"))?;
                    self.broker.cancel(&token)
                }
                ("launch", "POST") => self.launch(data),
                _ => Err(BrokerError::new("not_found", "Unknown open endpoint", 404)),
            }
        })();
        match result {
            Ok(value) => Ok((200, value)),
            Err(err) => Ok((
                err.status,
                json!({"ok": false, "error": err.message, "code": err.code}),
            )),
        }
    }

    fn require_token(&self, value: Option<&Value>) -> Result<String, BrokerError> {
        match value {
            Some(Value::String(text)) if !text.trim().is_empty() => Ok(text.trim().to_string()),
            _ => Err(BrokerError::new("missing_token", "A token is required", 400)),
        }
    }

    fn launch(&self, data: &Value) -> Result<Value, BrokerError> {
        let mut request = OpenRequest::from_json(data, "web", "api")?;
        request.persist = true;
        let minted = self.broker.request_open(request)?;
        let settings: OpenSettings = self.settings_store.load()?;
        if settings.reuse_instance && self.forward_to_instance {
            let payload = json!({
                "action": "open",
                "token": minted.get("token").cloned().unwrap_or(Value::Null),
                "excludeWindow": data.get("excludeWindow").and_then(|v| v.as_bool()).unwrap_or(false),
            });
            match send_to_instance(
                &payload,
                crate::instance::DEFAULT_TIMEOUT,
                self.instance_file.as_deref(),
                self.lock_file.as_deref(),
            ) {
                Err(InstanceError::Timeout) => {
                    return Err(BrokerError::new(
                        "instance_timeout",
                        "The running Formularly instance did not answer in time",
                        504,
                    ))
                }
                Ok(Some(forwarded)) if forwarded.get("ok").and_then(|v| v.as_bool()) == Some(true) => {
                    let token = minted.get("token").and_then(|v| v.as_str()).unwrap_or("");
                    let _ = self.broker.pending_store.remove_token(token);
                    let mut out = Map::new();
                    out.insert("ok".into(), Value::Bool(true));
                    out.insert("launched".into(), Value::Bool(false));
                    out.insert("via".into(), Value::String("instance".into()));
                    out.insert(
                        "focused".into(),
                        forwarded.get("focused").cloned().unwrap_or(Value::Bool(true)),
                    );
                    for key in ["equationId", "document", "rev", "mode", "url", "webUrl", "token"] {
                        out.insert(key.into(), minted.get(key).cloned().unwrap_or(Value::Null));
                    }
                    return Ok(Value::Object(out));
                }
                _ => {}
            }
        }
        let mut launched = false;
        if let Some(launcher) = &self.launcher {
            match launcher(&minted) {
                Ok(()) => launched = true,
                Err(err) => {
                    return Err(BrokerError::new(
                        "launch_failed",
                        format!("Could not start Formularly: {err}"),
                        502,
                    ))
                }
            }
        }
        let mut out = Map::new();
        out.insert("ok".into(), Value::Bool(true));
        out.insert("launched".into(), Value::Bool(launched));
        out.insert(
            "via".into(),
            Value::String(if launched { "launcher" } else { "pending" }.into()),
        );
        out.insert("focused".into(), Value::Bool(false));
        for key in ["equationId", "document", "rev", "mode", "url", "webUrl", "token"] {
            out.insert(key.into(), minted.get(key).cloned().unwrap_or(Value::Null));
        }
        Ok(Value::Object(out))
    }
}

/// Failure to parse a request before routing (malformed JSON or body).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ParseFailure {
    BadRequest(String),
}

impl From<BrokerError> for ParseFailure {
    fn from(_: BrokerError) -> Self {
        ParseFailure::BadRequest("Bad request".into())
    }
}

impl std::fmt::Display for ParseFailure {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ParseFailure::BadRequest(message) => f.write_str(message),
        }
    }
}

impl std::error::Error for ParseFailure {}

/// Decode a token from a query string (`?token=...`), used by the GET resolve
/// route and by browsers handing back a link.
pub fn token_from_query(query: &str) -> Option<String> {
    query_get(query, "token").map(|raw| percent_decode(&raw))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn isolated() -> (OpenApi, PathBuf) {
        let base = std::env::temp_dir().join(format!("formularly-openapi-{}", crate::util::random_hex_id(6)));
        let config = base.join("config");
        let runtime = base.join("runtime");
        std::fs::create_dir_all(&config).unwrap();
        std::fs::create_dir_all(&runtime).unwrap();
        let broker = OpenBroker::isolated(config, runtime);
        (OpenApi::new(broker), base)
    }

    fn post(api: &OpenApi, path: &str, body: Value) -> (u16, Value) {
        api.handle("POST", path, Some(&body)).unwrap()
    }

    fn get(api: &OpenApi, path: &str) -> (u16, Value) {
        api.handle("GET", path, None).unwrap()
    }

    #[test]
    fn health_request_resolve_consume_flow() {
        let (api, base) = isolated();
        let (status, health) = get(&api, "/api/open/health");
        assert_eq!(status, 200);
        assert_eq!(health["service"], "eqopen");
        assert_eq!(health["pending"], 0);

        let (status, minted) = post(
            &api,
            "/api/open/request",
            json!({
                "equationId": "eq_ABC123DEF456", "document": "paper.docx", "rev": 3,
                "mode": "window", "host": "word",
                "payload": {"ast": {"type": "math", "children": []}, "latex": "x^2"}
            }),
        );
        assert_eq!(status, 200, "{minted}");
        assert_eq!(minted["equationId"], "eq_ABC123DEF456");
        assert_eq!(minted["mode"], "window");
        assert_eq!(minted["hasPayload"], true);
        assert!(minted["url"].as_str().unwrap().starts_with("formularly://open?token="));
        let token = minted["token"].as_str().unwrap().to_string();

        let (status, resolved) = get(&api, &format!("/api/open/resolve?token={token}"));
        assert_eq!(status, 200);
        assert_eq!(resolved["consumed"], false);
        let (status, resolved_post) = post(&api, "/api/open/resolve", json!({"token": token}));
        assert_eq!(status, 200);
        assert_eq!(resolved_post["equationId"], "eq_ABC123DEF456");

        let (status, consumed) = post(&api, "/api/open/consume", json!({"token": token}));
        assert_eq!(status, 200, "{consumed}");
        assert_eq!(consumed["equationId"], "eq_ABC123DEF456");
        assert_eq!(consumed["document"], "paper.docx");
        assert_eq!(consumed["payload"]["latex"], "x^2");

        let (status, replay) = post(&api, "/api/open/consume", json!({"token": token}));
        assert_eq!(status, 410);
        assert_eq!(replay["code"], "already_consumed");

        let (status, active) = get(&api, "/api/open/active");
        assert_eq!(status, 200);
        assert_eq!(active["active"]["equationId"], "eq_ABC123DEF456");
        assert_eq!(active["openMode"], "panel");
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn mode_and_active_endpoints() {
        let (api, base) = isolated();
        let (status, data) = post(&api, "/api/open/mode", json!({"mode": "window"}));
        assert_eq!((status, data["openMode"].as_str()), (200, Some("window")));
        assert_eq!(get(&api, "/api/open/mode").1["openMode"], "window");
        let (status, data) = post(&api, "/api/open/mode", json!({"mode": "fullscreen"}));
        assert_eq!(status, 400);
        assert_eq!(data["code"], "invalid_mode");

        let (status, data) = post(&api, "/api/open/active", json!({"equationId": "eq_ABC", "rev": "4", "mode": "panel"}));
        assert_eq!(status, 200);
        assert_eq!(data["active"]["rev"], 4);
        assert_eq!(data["active"]["mode"], "panel");
        let (status, data) = post(&api, "/api/open/active", json!({"clear": true}));
        assert_eq!(status, 200);
        assert!(data["active"].is_null());
        let (status, data) = post(&api, "/api/open/active", json!({"equationId": "bad id"}));
        assert_eq!(status, 400);
        assert_eq!(data["code"], "invalid_field");
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn error_cases() {
        let (api, base) = isolated();
        assert_eq!(get(&api, "/api/open/nope").0, 404);
        assert_eq!(get(&api, "/api/open/consume").0, 404);
        let (status, data) = post(&api, "/api/open/request", json!({"id": "bad id"}));
        assert_eq!(status, 400);
        assert_eq!(data["code"], "invalid_field");
        let (status, data) = post(&api, "/api/open/request", json!({}));
        assert_eq!(status, 400);
        assert_eq!(data["code"], "missing_equation_id");
        let (status, data) = post(&api, "/api/open/consume", json!({"token": "not-a-token"}));
        assert_eq!(status, 400);
        assert_eq!(data["code"], "malformed");
        let (status, data) = post(&api, "/api/open/consume", json!({}));
        assert_eq!(status, 400);
        assert_eq!(data["code"], "missing_token");

        let minted = post(&api, "/api/open/request", json!({"id": "eq_ABC"})).1;
        let token = minted["token"].as_str().unwrap().to_string();
        let (status, data) = post(
            &api,
            "/api/open/consume",
            json!({"token": token, "equationId": "eq_OTHER0000000"}),
        );
        assert_eq!(status, 409);
        assert_eq!(data["code"], "equation_mismatch");
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn pending_and_cancel_endpoints() {
        let (api, base) = isolated();
        api.broker
            .pending_store
            .append(&json!({"token": "fq1.a.b", "equationId": "eq_ABC", "expiresAt": 9_999_999_999i64}))
            .unwrap();
        let (status, data) = get(&api, "/api/open/pending");
        assert_eq!(status, 200);
        assert_eq!(data["pending"].as_array().unwrap().len(), 1);
        let (status, data) = post(&api, "/api/open/pending/take", json!({}));
        assert_eq!(status, 200);
        assert_eq!(data["taken"].as_array().unwrap().len(), 1);
        assert_eq!(get(&api, "/api/open/pending").1["pending"].as_array().unwrap().len(), 0);
        api.broker
            .pending_store
            .append(&json!({"token": "fq1.c.d", "equationId": "eq_ABC", "expiresAt": 9_999_999_999i64}))
            .unwrap();
        let (status, data) = post(&api, "/api/open/pending/clear", json!({}));
        assert_eq!((status, data["cleared"].as_u64()), (200, Some(1)));

        let minted = post(&api, "/api/open/request", json!({"equationId": "eq_ABC"})).1;
        let token = minted["token"].as_str().unwrap().to_string();
        let (status, data) = post(&api, "/api/open/cancel", json!({"token": token}));
        assert_eq!(status, 200);
        assert_eq!(data["cancelled"], true);
        let (status, _) = post(&api, "/api/open/consume", json!({"token": token}));
        assert_eq!(status, 410);
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn origin_and_host_checks() {
        let (api, base) = isolated();
        let peer = Some("127.0.0.1");
        let mut headers = Headers::new();
        headers.set("Host", "127.0.0.1:8000");
        headers.set("Origin", "http://localhost:3000");
        assert_eq!(api.request_allowed(&headers, peer).0, true);

        let mut evil = Headers::new();
        evil.set("Host", "127.0.0.1:8000");
        evil.set("Origin", "https://evil.example");
        assert_eq!(api.request_allowed(&evil, peer).0, false);

        let mut bad_host = Headers::new();
        bad_host.set("Host", "evil.example");
        assert_eq!(api.request_allowed(&bad_host, peer).0, false);

        assert_eq!(api.request_allowed(&Headers::new(), Some("10.0.0.5")).0, false);
        assert_eq!(api.request_allowed(&Headers::new(), peer).0, true);

        api.settings_store
            .update(&[("allowedOrigins", json!(["https://app.example"]))])
            .unwrap();
        assert_eq!(api.request_allowed(&headers, peer).0, false);
        let mut app = Headers::new();
        app.set("Origin", "https://app.example");
        assert_eq!(api.request_allowed(&app, peer).0, true);
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn dispatch_handles_preflight_and_bad_json() {
        let (api, base) = isolated();
        let mut request = Request::new("OPTIONS", "/api/open/request");
        request.headers.set("Host", "127.0.0.1:8000");
        request.headers.set("Origin", "https://localhost:8443");
        request.headers.set("Access-Control-Request-Method", "POST");
        let response = api.dispatch(&request);
        assert_eq!(response.status, 204);
        assert_eq!(
            response.headers.get("access-control-allow-origin"),
            Some("https://localhost:8443")
        );
        assert!(response
            .headers
            .get("access-control-allow-methods")
            .unwrap()
            .contains("POST"));

        let mut evil = Request::new("OPTIONS", "/api/open/request");
        evil.headers.set("Host", "127.0.0.1:8000");
        evil.headers.set("Origin", "https://evil.example");
        assert_eq!(api.dispatch(&evil).status, 403);

        let mut broken = Request::new("POST", "/api/open/request");
        broken.headers.set("Host", "127.0.0.1:8000");
        broken.body = b"{broken json".to_vec();
        let response = api.dispatch(&broken);
        assert_eq!(response.status, 400);
        let parsed = response_to_json(response);
        assert_eq!(parsed["code"], "bad_request");

        let mut array_body = Request::new("POST", "/api/open/request");
        array_body.headers.set("Host", "127.0.0.1:8000");
        array_body.body = b"[]".to_vec();
        assert_eq!(api.dispatch(&array_body).status, 400);

        let mut ok = Request::new("POST", "/api/open/request");
        ok.headers.set("Host", "localhost:8000");
        ok.headers.set("Origin", "http://localhost:3000");
        ok.body = br#"{"equationId":"eq_ABC"}"#.to_vec();
        let response = api.dispatch(&ok);
        assert_eq!(response.status, 200);
        assert_eq!(
            response.headers.get("access-control-allow-origin"),
            Some("http://localhost:3000")
        );
        assert_eq!(response.headers.get("cache-control"), Some("no-store"));
        let _ = std::fs::remove_dir_all(&base);
    }

    fn response_to_json(response: Response) -> Value {
        match response.body {
            crate::http::Body::Bytes(bytes) => serde_json::from_slice(&bytes).unwrap(),
            _ => Value::Null,
        }
    }

    #[test]
    fn launch_without_instance_leaves_pending() {
        let (api, base) = isolated();
        let (status, data) = post(&api, "/api/open/launch", json!({"equationId": "eq_ABC"}));
        assert_eq!(status, 200, "{data}");
        assert_eq!(data["launched"], false);
        assert_eq!(data["via"], "pending");
        // The request was persisted for the next start.
        let pending = api.broker.file_pending().unwrap();
        assert_eq!(pending.len(), 1);
        assert_eq!(pending[0]["equationId"], "eq_ABC");
        let _ = std::fs::remove_dir_all(&base);
    }
}
