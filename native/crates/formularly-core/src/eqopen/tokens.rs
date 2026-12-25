//! Signed, short-lived open tokens for Formularly equation links.
//!
//! Wire format: ``fq1.<base64url(canonical-json-payload)>.<base64url(hmac-sha256)>``.
//! The payload is canonical JSON (sorted keys, compact separators, ASCII
//! escapes) so the same token is produced by the native and browser codecs.

use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

use super::settings::config_dir;

pub const TOKEN_VERSION: &str = "fq1";
pub const MAX_TOKEN_LENGTH: usize = 2048;
pub const MAX_PAYLOAD_BYTES: usize = 1024;
pub const MAX_DOCUMENT_LENGTH: usize = 1024;
pub const MAX_REV: i64 = 1_000_000_000;
pub const CLOCK_SKEW_SECONDS: i64 = 300;
pub const DEFAULT_TTL: i64 = 900;
pub const MODES: [&str; 3] = ["panel", "window", "auto"];
pub const ACTIONS: [&str; 2] = ["open", "edit"];
pub const HOSTS: [&str; 6] = ["word", "powerpoint", "web", "cli", "app", "other"];
pub const KEYFILE_NAME: &str = "open-token.key";

/// A token failed validation; `code` is stable for API responses.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TokenError {
    pub code: &'static str,
    pub message: String,
}

impl TokenError {
    pub fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self { code, message: message.into() }
    }
}

impl std::fmt::Display for TokenError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.code, self.message)
    }
}

impl std::error::Error for TokenError {}

fn is_id_char(c: char) -> bool {
    c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | ':' | '-')
}

fn valid_equation_id(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.is_empty() || bytes.len() > 64 {
        return false;
    }
    if !bytes[0].is_ascii_alphanumeric() {
        return false;
    }
    if !value.chars().all(is_id_char) {
        return false;
    }
    !value.contains("..")
}

pub fn validate_equation_id(value: &str) -> Result<String, TokenError> {
    if !valid_equation_id(value) {
        return Err(TokenError::new(
            "invalid_field",
            "Equation id contains unsupported characters",
        ));
    }
    Ok(value.to_string())
}

pub fn validate_document(value: Option<&str>) -> Result<Option<String>, TokenError> {
    match value {
        None => Ok(None),
        Some(text) => {
            if text.len() > MAX_DOCUMENT_LENGTH {
                return Err(TokenError::new("invalid_field", "Document reference is too long"));
            }
            if text.chars().any(|c| (c as u32) < 32 || c == '\u{7f}') {
                return Err(TokenError::new(
                    "invalid_field",
                    "Document reference contains control characters",
                ));
            }
            Ok(Some(text.to_string()))
        }
    }
}

pub fn validate_rev(value: Option<i64>) -> Result<Option<i64>, TokenError> {
    match value {
        None => Ok(None),
        Some(rev) if (0..=MAX_REV).contains(&rev) => Ok(Some(rev)),
        Some(_) => Err(TokenError::new("invalid_field", "Revision must be a non-negative integer")),
    }
}

pub fn validate_mode(value: Option<&str>) -> Result<String, TokenError> {
    match value {
        None => Ok("auto".to_string()),
        Some(mode) if MODES.contains(&mode) => Ok(mode.to_string()),
        Some(_) => Err(TokenError::new("invalid_field", "Mode must be 'panel', 'window' or 'auto'")),
    }
}

fn valid_host(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.is_empty() || bytes.len() > 32 {
        return false;
    }
    if !bytes[0].is_ascii_lowercase() {
        return false;
    }
    bytes
        .iter()
        .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || *b == b'_' || *b == b'-')
}

pub fn validate_host(value: Option<&str>) -> Result<String, TokenError> {
    match value {
        None => Ok("other".to_string()),
        Some(host) if valid_host(host) => Ok(host.to_string()),
        Some(_) => Err(TokenError::new("invalid_field", "Host tag is not valid")),
    }
}

pub fn validate_action(value: Option<&str>) -> Result<String, TokenError> {
    match value {
        None => Ok("open".to_string()),
        Some(action) if ACTIONS.contains(&action) => Ok(action.to_string()),
        Some(_) => Err(TokenError::new("invalid_field", "Action must be 'open' or 'edit'")),
    }
}

fn valid_nonce(value: &str) -> bool {
    let bytes = value.as_bytes();
    if !(8..=64).contains(&bytes.len()) {
        return false;
    }
    bytes
        .iter()
        .all(|b| b.is_ascii_alphanumeric() || *b == b'_' || *b == b'-')
}

pub fn new_nonce() -> String {
    let mut raw = [0u8; 12];
    let _ = getrandom::getrandom(&mut raw);
    URL_SAFE_NO_PAD.encode(raw)
}

pub fn generate_key() -> [u8; 32] {
    let mut key = [0u8; 32];
    let _ = getrandom::getrandom(&mut key);
    key
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OpenToken {
    pub equation_id: String,
    pub issued_at: i64,
    pub nonce: String,
    pub document: Option<String>,
    pub rev: Option<i64>,
    pub mode: String,
    pub host: String,
    pub action: String,
    pub expires_at: Option<i64>,
    pub version: i64,
}

impl OpenToken {
    /// A token with the default mode, host, action and version.
    pub fn new(equation_id: &str, issued_at: i64, nonce: &str) -> Self {
        Self {
            equation_id: equation_id.to_string(),
            issued_at,
            nonce: nonce.to_string(),
            document: None,
            rev: None,
            mode: "auto".to_string(),
            host: "other".to_string(),
            action: "open".to_string(),
            expires_at: None,
            version: 1,
        }
    }

    pub fn to_payload(&self) -> Map<String, Value> {
        let mut payload = Map::new();
        payload.insert("v".into(), Value::from(self.version));
        payload.insert("id".into(), Value::from(self.equation_id.clone()));
        payload.insert("mode".into(), Value::from(self.mode.clone()));
        payload.insert("host".into(), Value::from(self.host.clone()));
        payload.insert("act".into(), Value::from(self.action.clone()));
        payload.insert("iat".into(), Value::from(self.issued_at));
        payload.insert("nonce".into(), Value::from(self.nonce.clone()));
        if let Some(doc) = &self.document {
            payload.insert("doc".into(), Value::from(doc.clone()));
        }
        if let Some(rev) = self.rev {
            payload.insert("rev".into(), Value::from(rev));
        }
        if let Some(exp) = self.expires_at {
            payload.insert("exp".into(), Value::from(exp));
        }
        payload
    }

    pub fn from_payload(payload: &Value) -> Result<OpenToken, TokenError> {
        let map = match payload {
            Value::Object(map) => map,
            _ => return Err(TokenError::new("malformed", "Token payload is not an object")),
        };
        let allowed = ["v", "id", "doc", "rev", "mode", "host", "act", "iat", "nonce", "exp"];
        if map.keys().any(|key| !allowed.contains(&key.as_str())) {
            return Err(TokenError::new("invalid_field", "Token has unknown fields"));
        }
        let version = map.get("v");
        if version.and_then(Value::as_i64) != Some(1) || !matches!(version, Some(Value::Number(_))) {
            return Err(TokenError::new("unsupported_version", "Unsupported token version"));
        }
        let equation_id = match map.get("id") {
            Some(Value::String(text)) => validate_equation_id(text)?,
            _ => return Err(TokenError::new("invalid_field", "Equation id must be a string")),
        };
        let document = match map.get("doc") {
            None | Some(Value::Null) => None,
            Some(Value::String(text)) => validate_document(Some(text))?,
            Some(_) => return Err(TokenError::new("invalid_field", "Document reference must be a string")),
        };
        let rev = match map.get("rev") {
            None | Some(Value::Null) => None,
            Some(Value::Number(n)) if n.is_i64() => validate_rev(n.as_i64())?,
            Some(_) => return Err(TokenError::new("invalid_field", "Revision must be a non-negative integer")),
        };
        let mode = match map.get("mode") {
            None | Some(Value::Null) => "auto".to_string(),
            Some(Value::String(text)) => validate_mode(Some(text))?,
            Some(_) => return Err(TokenError::new("invalid_field", "Mode must be 'panel', 'window' or 'auto'")),
        };
        let host = match map.get("host") {
            None => "other".to_string(),
            Some(Value::String(text)) if valid_host(text) => text.clone(),
            _ => return Err(TokenError::new("invalid_field", "Host tag is not valid")),
        };
        let action = match map.get("act") {
            None | Some(Value::Null) => "open".to_string(),
            Some(Value::String(text)) => validate_action(Some(text))?,
            Some(_) => return Err(TokenError::new("invalid_field", "Action must be 'open' or 'edit'")),
        };
        let issued_at = match map.get("iat") {
            Some(Value::Number(n)) if n.is_i64() && n.as_i64().unwrap() >= 0 => n.as_i64().unwrap(),
            _ => return Err(TokenError::new("invalid_field", "Issued-at time is not valid")),
        };
        let expires_at = match map.get("exp") {
            None | Some(Value::Null) => None,
            Some(Value::Number(n)) if n.is_i64() => {
                let exp = n.as_i64().unwrap();
                if exp < 0 {
                    return Err(TokenError::new("invalid_field", "Expiry time is not valid"));
                }
                if exp <= issued_at {
                    return Err(TokenError::new("invalid_field", "Expiry must be after the issue time"));
                }
                Some(exp)
            }
            Some(_) => return Err(TokenError::new("invalid_field", "Expiry time is not valid")),
        };
        let nonce = match map.get("nonce") {
            Some(Value::String(text)) if valid_nonce(text) => text.clone(),
            _ => return Err(TokenError::new("invalid_field", "Nonce is not valid")),
        };
        Ok(OpenToken {
            equation_id,
            issued_at,
            nonce,
            document,
            rev,
            mode,
            host,
            action,
            expires_at,
            version: 1,
        })
    }

    pub fn is_expired(&self, now: Option<i64>) -> bool {
        match self.expires_at {
            None => false,
            Some(exp) => now.unwrap_or_else(now_unix) > exp,
        }
    }

    pub fn to_json(&self) -> Value {
        let mut map = Map::new();
        map.insert("equationId".into(), Value::from(self.equation_id.clone()));
        map.insert(
            "document".into(),
            self.document.clone().map(Value::from).unwrap_or(Value::Null),
        );
        map.insert("rev".into(), self.rev.map(Value::from).unwrap_or(Value::Null));
        map.insert("mode".into(), Value::from(self.mode.clone()));
        map.insert("host".into(), Value::from(self.host.clone()));
        map.insert("action".into(), Value::from(self.action.clone()));
        map.insert("issuedAt".into(), Value::from(self.issued_at));
        map.insert(
            "expiresAt".into(),
            self.expires_at.map(Value::from).unwrap_or(Value::Null),
        );
        map.insert("nonce".into(), Value::from(self.nonce.clone()));
        map.insert("version".into(), Value::from(self.version));
        Value::Object(map)
    }
}

pub fn now_unix() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

pub fn b64url_encode(data: &[u8]) -> String {
    URL_SAFE_NO_PAD.encode(data)
}

pub fn b64url_decode(text: &str) -> Result<Vec<u8>, TokenError> {
    if text.is_empty()
        || !text
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
    {
        return Err(TokenError::new("malformed", "Token part is not base64url"));
    }
    let data = URL_SAFE_NO_PAD
        .decode(text.as_bytes())
        .map_err(|_| TokenError::new("malformed", "Token part is not base64url"))?;
    if URL_SAFE_NO_PAD.encode(&data) != text {
        return Err(TokenError::new("malformed", "Token part is not canonical base64url"));
    }
    Ok(data)
}

fn hmac_sha256(key: &[u8], message: &[u8]) -> [u8; 32] {
    let mut block = [0u8; 64];
    if key.len() > 64 {
        let mut hasher = Sha256::new();
        hasher.update(key);
        let digest = hasher.finalize();
        block[..32].copy_from_slice(&digest);
    } else {
        block[..key.len()].copy_from_slice(key);
    }
    let mut inner_pad = [0x36u8; 64];
    let mut outer_pad = [0x5cu8; 64];
    for i in 0..64 {
        inner_pad[i] ^= block[i];
        outer_pad[i] ^= block[i];
    }
    let mut inner = Sha256::new();
    inner.update(inner_pad);
    inner.update(message);
    let inner_digest = inner.finalize();
    let mut outer = Sha256::new();
    outer.update(outer_pad);
    outer.update(inner_digest);
    let digest = outer.finalize();
    let mut out = [0u8; 32];
    out.copy_from_slice(&digest);
    out
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for (x, y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

/// Serialise a JSON value in canonical ASCII form: sorted keys, compact
/// separators and every non-ASCII character written as a `\uXXXX` escape.
pub fn canonical_ascii_json(value: &Value) -> String {
    let mut out = String::new();
    write_canonical(value, &mut out);
    out
}

fn write_escaped_string(text: &str, out: &mut String) {
    out.push('"');
    for ch in text.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 || (c as u32) > 0x7e => {
                let code = c as u32;
                if code > 0xffff {
                    let adjusted = code - 0x10000;
                    let high = 0xd800 + (adjusted >> 10);
                    let low = 0xdc00 + (adjusted & 0x3ff);
                    out.push_str(&format!("\\u{:04x}\\u{:04x}", high, low));
                } else {
                    out.push_str(&format!("\\u{:04x}", code));
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn write_canonical(value: &Value, out: &mut String) {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                out.push_str(&i.to_string());
            } else {
                out.push_str(&n.to_string());
            }
        }
        Value::String(text) => write_escaped_string(text, out),
        Value::Array(items) => {
            out.push('[');
            for (index, item) in items.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                write_canonical(item, out);
            }
            out.push(']');
        }
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            out.push('{');
            for (index, key) in keys.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                write_escaped_string(key, out);
                out.push(':');
                write_canonical(&map[*key], out);
            }
            out.push('}');
        }
    }
}

fn read_key_bytes(raw: &[u8]) -> Result<[u8; 32], TokenError> {
    if raw.len() == 32 {
        let mut key = [0u8; 32];
        key.copy_from_slice(raw);
        return Ok(key);
    }
    let text = String::from_utf8_lossy(raw);
    let stripped = text.trim();
    if stripped.len() == 64 && stripped.bytes().all(|b| b.is_ascii_hexdigit()) {
        let mut key = [0u8; 32];
        let mut ok = true;
        for i in 0..32 {
            match u8::from_str_radix(&stripped[i * 2..i * 2 + 2], 16) {
                Ok(value) => key[i] = value,
                Err(_) => {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            return Ok(key);
        }
    }
    let trimmed = stripped.trim_end_matches('=');
    if stripped.len() == 43 || stripped.len() == 44 {
        if let Ok(decoded) = b64url_decode(trimmed) {
            if decoded.len() == 32 {
                let mut key = [0u8; 32];
                key.copy_from_slice(&decoded);
                return Ok(key);
            }
        }
    }
    Err(TokenError::new("invalid_key", "Open-token key file is not a 32-byte key"))
}

pub fn key_path(config_path: Option<&Path>) -> PathBuf {
    match config_path {
        Some(path) => path.to_path_buf(),
        None => config_dir(false).join(KEYFILE_NAME),
    }
}

/// Return the per-user signing key, creating it with owner-only permissions.
pub fn load_or_create_key(path: Option<&Path>) -> Result<[u8; 32], TokenError> {
    let target = key_path(path);
    match std::fs::read(&target) {
        Ok(raw) => return read_key_bytes(&raw),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => {}
        Err(err) => {
            return Err(TokenError::new(
                "invalid_key",
                format!("Could not read signing key: {}", err),
            ))
        }
    }
    if let Some(parent) = target.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let key = generate_key();
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    match options.open(&target) {
        Ok(mut file) => {
            use std::io::Write;
            if file.write_all(&key).is_err() {
                let _ = std::fs::remove_file(&target);
                return Err(TokenError::new("invalid_key", "Could not write signing key"));
            }
            let _ = file.flush();
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = std::fs::set_permissions(&target, std::fs::Permissions::from_mode(0o600));
            }
            Ok(key)
        }
        Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => {
            let raw = std::fs::read(&target).map_err(|_| {
                TokenError::new("invalid_key", "Could not read signing key")
            })?;
            read_key_bytes(&raw)
        }
        Err(err) => Err(TokenError::new("invalid_key", format!("Could not create signing key: {}", err))),
    }
}

/// Sign and verify open tokens with a current key and optional rotated keys.
#[derive(Debug, Clone)]
pub struct TokenCodec {
    keys: Vec<[u8; 32]>,
}

impl TokenCodec {
    pub fn new(key: [u8; 32], previous: &[[u8; 32]]) -> Self {
        let mut keys = vec![key];
        keys.extend_from_slice(previous);
        Self { keys }
    }

    pub fn from_key_bytes(key: &[u8], previous: &[&[u8]]) -> Result<Self, TokenError> {
        if key.len() != 32 {
            return Err(TokenError::new("invalid_key", "Signing key must be 32 bytes"));
        }
        let mut keys = vec![];
        let mut current = [0u8; 32];
        current.copy_from_slice(key);
        keys.push(current);
        for old in previous {
            if old.len() != 32 {
                return Err(TokenError::new("invalid_key", "Previous signing key must be 32 bytes"));
            }
            let mut entry = [0u8; 32];
            entry.copy_from_slice(old);
            keys.push(entry);
        }
        Ok(Self { keys })
    }

    pub fn from_config(path: Option<&Path>) -> Result<Self, TokenError> {
        Ok(Self { keys: vec![load_or_create_key(path)?] })
    }

    pub fn key_count(&self) -> usize {
        self.keys.len()
    }

    fn sign_bytes(&self, key: &[u8; 32], message: &[u8]) -> String {
        b64url_encode(&hmac_sha256(key, message))
    }

    pub fn mint(&self, token: &OpenToken) -> Result<String, TokenError> {
        let payload = Value::Object(token.to_payload());
        let encoded = b64url_encode(canonical_ascii_json(&payload).as_bytes());
        let signing_input = format!("{}.{}", TOKEN_VERSION, encoded);
        if signing_input.len() > MAX_TOKEN_LENGTH {
            return Err(TokenError::new("too_long", "Token payload is too long"));
        }
        let signature = self.sign_bytes(&self.keys[0], signing_input.as_bytes());
        let compact = format!("{}.{}", signing_input, signature);
        if compact.len() > MAX_TOKEN_LENGTH {
            return Err(TokenError::new("too_long", "Token is too long"));
        }
        Ok(compact)
    }

    /// Mint a token for one equation. Returns the compact string and the token.
    pub fn mint_open(
        &self,
        equation_id: &str,
        document: Option<&str>,
        rev: Option<i64>,
        mode: Option<&str>,
        host: Option<&str>,
        action: Option<&str>,
        ttl: Option<i64>,
        now: Option<i64>,
        nonce: Option<&str>,
    ) -> Result<(String, OpenToken), TokenError> {
        let now_i = now.unwrap_or_else(now_unix);
        let issued = validate_equation_id(equation_id)?;
        let expires_at = match ttl {
            Some(value) => Some(now_i + value),
            None => None,
        };
        let token = OpenToken {
            equation_id: issued,
            issued_at: now_i,
            nonce: nonce.map(|s| s.to_string()).unwrap_or_else(new_nonce),
            document: validate_document(document)?,
            rev: validate_rev(rev)?,
            mode: validate_mode(mode)?,
            host: validate_host(host)?,
            action: validate_action(action)?,
            expires_at,
            version: 1,
        };
        if let Some(exp) = token.expires_at {
            if exp <= token.issued_at {
                return Err(TokenError::new("invalid_field", "Token lifetime must be positive"));
            }
        }
        if !valid_nonce(&token.nonce) {
            return Err(TokenError::new("invalid_field", "Nonce is not valid"));
        }
        let compact = self.mint(&token)?;
        Ok((compact, token))
    }

    fn split(compact: &str) -> Result<(&str, &str, &str), TokenError> {
        if compact.len() > MAX_TOKEN_LENGTH {
            return Err(TokenError::new("too_long", "Token is too long"));
        }
        if compact.is_empty()
            || compact.chars().any(|ch| (ch as u32) < 33 || (ch as u32) > 126)
        {
            return Err(TokenError::new("malformed", "Token contains invalid characters"));
        }
        let parts: Vec<&str> = compact.split('.').collect();
        if parts.len() != 3 {
            return Err(TokenError::new("malformed", "Token must have three dot-separated parts"));
        }
        let (version, payload_b64, signature) = (parts[0], parts[1], parts[2]);
        if version != TOKEN_VERSION {
            return Err(TokenError::new("unsupported_version", "Unsupported token version"));
        }
        if payload_b64.is_empty() || signature.is_empty() {
            return Err(TokenError::new("malformed", "Token is missing a payload or signature"));
        }
        Ok((version, payload_b64, signature))
    }

    pub fn verify(&self, compact: &str, now: Option<i64>, check_expiry: bool) -> Result<OpenToken, TokenError> {
        self.verify_with_max_length(compact, now, check_expiry, MAX_TOKEN_LENGTH)
    }

    pub fn verify_with_max_length(
        &self,
        compact: &str,
        now: Option<i64>,
        check_expiry: bool,
        max_length: usize,
    ) -> Result<OpenToken, TokenError> {
        if compact.len() > max_length {
            return Err(TokenError::new("too_long", "Token is too long"));
        }
        let (version, payload_b64, signature) = Self::split(compact)?;
        let signing_input = format!("{}.{}", version, payload_b64);
        let sig_bytes = b64url_decode(signature)
            .map_err(|_| TokenError::new("malformed", "Token signature is not valid base64url"))?;
        if sig_bytes.len() != 32 {
            return Err(TokenError::new("malformed", "Token signature has the wrong length"));
        }
        let mut matched = false;
        for key in &self.keys {
            let expected = hmac_sha256(key, signing_input.as_bytes());
            if constant_time_eq(&expected, &sig_bytes) {
                matched = true;
                break;
            }
        }
        if !matched {
            return Err(TokenError::new("bad_signature", "Token signature does not match"));
        }
        let payload_bytes = b64url_decode(payload_b64)?;
        if payload_bytes.len() > MAX_PAYLOAD_BYTES {
            return Err(TokenError::new("too_long", "Token payload is too large"));
        }
        let payload: Value = serde_json::from_slice(&payload_bytes)
            .map_err(|_| TokenError::new("malformed", "Token payload is not valid JSON"))?;
        let token = OpenToken::from_payload(&payload)?;
        let current = now.unwrap_or_else(now_unix);
        if token.issued_at > current + CLOCK_SKEW_SECONDS {
            return Err(TokenError::new("not_yet_valid", "Token was issued in the future"));
        }
        if check_expiry {
            if let Some(exp) = token.expires_at {
                if current > exp {
                    return Err(TokenError::new("expired", "Token has expired"));
                }
            }
        }
        Ok(token)
    }

    /// Return the payload without checking the signature (diagnostics only).
    pub fn inspect(&self, compact: &str) -> Result<Map<String, Value>, TokenError> {
        let (_, payload_b64, _) = Self::split(compact)?;
        let bytes = b64url_decode(payload_b64)?;
        let value: Value = serde_json::from_slice(&bytes)
            .map_err(|_| TokenError::new("malformed", "Token payload is not valid JSON"))?;
        match value {
            Value::Object(map) => Ok(map),
            _ => Err(TokenError::new("malformed", "Token payload is not an object")),
        }
    }
}

/// Return a copy of `token` with a different open mode.
pub fn with_mode(token: &OpenToken, mode: &str) -> Result<OpenToken, TokenError> {
    let mut out = token.clone();
    out.mode = validate_mode(Some(mode))?;
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn key(seed: u8) -> [u8; 32] {
        [seed; 32]
    }

    fn sign_raw(key: &[u8; 32], payload: &Value) -> String {
        let encoded = b64url_encode(canonical_ascii_json(payload).as_bytes());
        let signing_input = format!("fq1.{}", encoded);
        let sig = b64url_encode(&hmac_sha256(key, signing_input.as_bytes()));
        format!("{}.{}", signing_input, sig)
    }

    #[test]
    fn round_trip_carries_every_field() {
        let codec = TokenCodec::new(key(7), &[]);
        let (token, obj) = codec
            .mint_open(
                "eq_ABC123DEF456",
                Some(r"C:\Docs\paper.docx"),
                Some(7),
                Some("window"),
                Some("word"),
                Some("edit"),
                Some(120),
                Some(1_700_000_000),
                None,
            )
            .unwrap();
        let parsed = codec.verify(&token, Some(1_700_000_010), true).unwrap();
        assert_eq!(parsed, obj);
        assert_eq!(parsed.equation_id, "eq_ABC123DEF456");
        assert_eq!(parsed.document.as_deref(), Some(r"C:\Docs\paper.docx"));
        assert_eq!(parsed.rev, Some(7));
        assert_eq!(parsed.mode, "window");
        assert_eq!(parsed.host, "word");
        assert_eq!(parsed.action, "edit");
        assert_eq!(parsed.expires_at, Some(1_700_000_120));
        assert!(token.starts_with("fq1."));
        assert_eq!(token.split('.').count(), 3);
        assert_eq!(codec.inspect(&token).unwrap()["id"], "eq_ABC123DEF456");
        assert_eq!(codec.inspect(&token).unwrap()["rev"], 7);
    }

    #[test]
    fn uuid_style_id_is_accepted() {
        let codec = TokenCodec::new(key(1), &[]);
        let (token, _) = codec
            .mint_open("6f1c2b7e-0a11-4c5d-9e8f-1234567890ab", None, None, Some("panel"), Some("powerpoint"), None, Some(DEFAULT_TTL), None, None)
            .unwrap();
        assert_eq!(
            codec.verify(&token, None, true).unwrap().equation_id,
            "6f1c2b7e-0a11-4c5d-9e8f-1234567890ab"
        );
    }

    #[test]
    fn tampered_payload_and_signature_rejected() {
        let codec = TokenCodec::new(key(2), &[]);
        let (token, _) = codec
            .mint_open("eq_ABC123DEF456", None, None, Some("panel"), None, None, Some(DEFAULT_TTL), None, None)
            .unwrap();
        let parts: Vec<&str> = token.split('.').collect();
        let decoded = b64url_decode(parts[1]).unwrap();
        let mut data: Value = serde_json::from_slice(&decoded).unwrap();
        data["id"] = Value::from("eq_OTHER0000000");
        let bad_payload = b64url_encode(canonical_ascii_json(&data).as_bytes());
        let err = codec
            .verify(&format!("{}.{}.{}", parts[0], bad_payload, parts[2]), None, true)
            .unwrap_err();
        assert_eq!(err.code, "bad_signature");
        let mut sig = b64url_decode(parts[2]).unwrap();
        sig[0] ^= 1;
        let flipped = b64url_encode(&sig);
        let err = codec
            .verify(&format!("{}.{}.{}", parts[0], parts[1], flipped), None, true)
            .unwrap_err();
        assert_eq!(err.code, "bad_signature");
    }

    #[test]
    fn wrong_key_rejected_and_rotated_key_verifies() {
        let old_key = key(3);
        let old_codec = TokenCodec::new(old_key, &[]);
        let (token, _) = old_codec
            .mint_open("eq_ABC123DEF456", None, None, None, None, None, Some(DEFAULT_TTL), None, None)
            .unwrap();
        let rotated = TokenCodec::new(key(4), &[old_key]);
        assert_eq!(rotated.verify(&token, None, true).unwrap().equation_id, "eq_ABC123DEF456");
        assert_eq!(rotated.key_count(), 2);
        let fresh = TokenCodec::new(key(5), &[]);
        assert_eq!(fresh.verify(&token, None, true).unwrap_err().code, "bad_signature");
    }

    #[test]
    fn expiry_boundary_and_clock_skew() {
        let codec = TokenCodec::new(key(6), &[]);
        let (token, _) = codec
            .mint_open("eq_ABC123DEF456", None, None, None, None, None, Some(60), Some(1_000), None)
            .unwrap();
        assert_eq!(codec.verify(&token, Some(1_060), true).unwrap().equation_id, "eq_ABC123DEF456");
        assert_eq!(codec.verify(&token, Some(1_061), true).unwrap_err().code, "expired");
        assert_eq!(
            codec.verify(&token, Some(9_999), false).unwrap().equation_id,
            "eq_ABC123DEF456"
        );
        let (future, _) = codec
            .mint_open("eq_ABC123DEF456", None, None, None, None, None, Some(60), Some(10_000), None)
            .unwrap();
        assert_eq!(codec.verify(&future, Some(9_699), true).unwrap_err().code, "not_yet_valid");
        assert_eq!(codec.verify(&future, Some(9_900), true).unwrap().equation_id, "eq_ABC123DEF456");
    }

    #[test]
    fn no_expiry_token() {
        let codec = TokenCodec::new(key(8), &[]);
        let (token, obj) = codec
            .mint_open("eq_ABC123DEF456", None, None, None, None, None, None, Some(500), None)
            .unwrap();
        assert!(obj.expires_at.is_none());
        assert_eq!(codec.verify(&token, Some(99_999), true).unwrap().equation_id, "eq_ABC123DEF456");
    }

    #[test]
    fn invalid_fields_rejected_at_mint() {
        let codec = TokenCodec::new(key(9), &[]);
        for ident in ["", "bad id", "../etc", "a/b", "a..b", &"x".repeat(65), "eq_\n1"] {
            assert!(codec
                .mint_open(ident, None, None, None, None, None, Some(DEFAULT_TTL), None, None)
                .is_err(), "{ident:?}");
        }
        assert!(codec.mint_open("eq_ABC123DEF456", None, None, Some("fullscreen"), None, None, Some(DEFAULT_TTL), None, None).is_err());
        assert!(codec.mint_open("eq_ABC123DEF456", None, None, None, Some("Bad Host"), None, Some(DEFAULT_TTL), None, None).is_err());
        assert!(codec.mint_open("eq_ABC123DEF456", None, Some(-1), None, None, None, Some(DEFAULT_TTL), None, None).is_err());
        assert!(codec.mint_open("eq_ABC123DEF456", Some("bad\u{1}doc"), None, None, None, None, Some(DEFAULT_TTL), None, None).is_err());
        assert!(codec.mint_open("eq_ABC123DEF456", Some(&"x".repeat(1025)), None, None, None, None, Some(DEFAULT_TTL), None, None).is_err());
        assert!(codec.mint_open("eq_ABC123DEF456", None, None, None, None, Some("delete"), Some(DEFAULT_TTL), None, None).is_err());
        assert!(codec.mint_open("eq_ABC123DEF456", None, None, None, None, None, Some(0), None, None).is_err());
    }

    #[test]
    fn unknown_payload_field_rejected_even_when_signed() {
        let codec = TokenCodec::new(key(10), &[]);
        let payload = serde_json::json!({
            "v": 1, "id": "eq_ABC123DEF456", "mode": "panel", "host": "word",
            "act": "open", "iat": 100, "nonce": "nonce12345678", "extra": "nope"
        });
        let token = sign_raw(&key(10), &payload);
        assert_eq!(codec.verify(&token, Some(100), true).unwrap_err().code, "invalid_field");
    }

    #[test]
    fn unsupported_version_and_malformed_forms() {
        let codec = TokenCodec::new(key(11), &[]);
        let payload = serde_json::json!({
            "v": 2, "id": "eq_ABC123DEF456", "mode": "panel", "host": "word",
            "act": "open", "iat": 100, "nonce": "nonce12345678"
        });
        let token = sign_raw(&key(11), &payload);
        assert_eq!(codec.verify(&token, Some(100), true).unwrap_err().code, "unsupported_version");
        for bad in ["", "abc", "fq1.onlytwo", "fq1..sig", "fq2.a.b", "fq1.a b.c", "fq1.a.b.c"] {
            assert!(codec.verify(bad, Some(100), true).is_err(), "{bad:?}");
        }
        let long = format!("fq1.{}.sig", "A".repeat(5000));
        assert_eq!(codec.verify(&long, None, true).unwrap_err().code, "too_long");
    }

    #[test]
    fn non_canonical_base64_rejected() {
        let codec = TokenCodec::new(key(12), &[]);
        let (token, _) = codec
            .mint_open("eq_ABC123DEF456", None, None, None, None, None, Some(DEFAULT_TTL), None, None)
            .unwrap();
        let parts: Vec<&str> = token.split('.').collect();
        let padded = format!("{}.{}=.{}", parts[0], parts[1], parts[2]);
        assert!(codec.verify(&padded, None, true).is_err());
    }

    #[test]
    fn codec_requires_32_byte_key() {
        assert_eq!(TokenCodec::from_key_bytes(b"short", &[]).unwrap_err().code, "invalid_key");
        assert!(TokenCodec::from_key_bytes(&key(13), &[&[0u8; 31]]).is_err());
    }

    #[test]
    fn matches_the_reference_token_bytes() {
        let mut key = [0u8; 32];
        for (i, slot) in key.iter_mut().enumerate() {
            *slot = i as u8;
        }
        let codec = TokenCodec::new(key, &[]);
        let (token, _) = codec
            .mint_open(
                "eq_ABC123DEF456",
                Some(r"C:\Docs\paper.docx"),
                Some(7),
                Some("window"),
                Some("word"),
                Some("edit"),
                Some(120),
                Some(1_700_000_000),
                Some("nonce12345678"),
            )
            .unwrap();
        assert_eq!(
            token,
            "fq1.eyJhY3QiOiJlZGl0IiwiZG9jIjoiQzpcXERvY3NcXHBhcGVyLmRvY3giLCJleHAiOjE3MDAwMDAxMjAsImhvc3QiOiJ3b3JkIiwiaWF0IjoxNzAwMDAwMDAwLCJpZCI6ImVxX0FCQzEyM0RFRjQ1NiIsIm1vZGUiOiJ3aW5kb3ciLCJub25jZSI6Im5vbmNlMTIzNDU2NzgiLCJyZXYiOjcsInYiOjF9.tOSnZSOsS2Fd5ag52dzMj4ci3QzBAXpYU5b6qo_Z5W0"
        );
        assert_eq!(codec.verify(&token, Some(1_700_000_010), true).unwrap().rev, Some(7));
    }

    #[test]
    fn canonical_ascii_json_matches_python_layout() {
        let payload = serde_json::json!({"v": 1, "id": "eq_A", "doc": "caf\u{e9}", "iat": 10});
        assert_eq!(
            canonical_ascii_json(&payload),
            "{\"doc\":\"caf\\u00e9\",\"iat\":10,\"id\":\"eq_A\",\"v\":1}"
        );
    }

    #[test]
    fn key_file_created_once_and_formats_accepted() {
        let dir = std::env::temp_dir().join(format!("formularly-key-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("config").join("open-token.key");
        let first = load_or_create_key(Some(&path)).unwrap();
        assert_eq!(first.len(), 32);
        assert_eq!(std::fs::read(&path).unwrap(), first);
        assert_eq!(load_or_create_key(Some(&path)).unwrap(), first);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600);
        }
        let key = generate_key();
        let hex_path = dir.join("hex.key");
        let hex: String = key.iter().map(|b| format!("{:02x}", b)).collect();
        std::fs::write(&hex_path, hex).unwrap();
        assert_eq!(load_or_create_key(Some(&hex_path)).unwrap(), key);
        let b64_path = dir.join("b64.key");
        std::fs::write(&b64_path, base64::engine::general_purpose::URL_SAFE.encode(key)).unwrap();
        assert_eq!(load_or_create_key(Some(&b64_path)).unwrap(), key);
        let bad_path = dir.join("bad.key");
        std::fs::write(&bad_path, "not a key").unwrap();
        assert_eq!(load_or_create_key(Some(&bad_path)).unwrap_err().code, "invalid_key");
        let _ = std::fs::remove_dir_all(&dir);
    }
}
