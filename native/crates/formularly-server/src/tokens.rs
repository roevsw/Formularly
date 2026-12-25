//! Signed, short-lived open tokens for Formularly equation links.
//!
//! A token names one equation object (id, optional document, revision), where
//! it should open (`panel` or `window`), which host asked for it, and when it
//! expires. Tokens are URL-safe and HMAC-SHA256 signed with a per-user key, so
//! the local service can mint links that a browser, a Word/PowerPoint add-in
//! or the OS URL handler hands back without allowing forged requests.
//!
//! Wire format: `fq1.<base64url(canonical-json-payload)>.<base64url(hmac)>`.
//! The payload is ASCII-only JSON with sorted keys, byte-compatible with the
//! format the Python service used, so existing key files keep working.

use crate::settings::config_dir;
use crate::util::{
    base64url_decode, base64url_encode, constant_time_eq, hmac_sha256, json_escape_ascii, now_unix,
    random_bytes, random_token,
};
use serde_json::{Map, Value};

pub const TOKEN_VERSION: &str = "fq1";
pub const MAX_TOKEN_LENGTH: usize = 2048;
pub const MAX_PAYLOAD_BYTES: usize = 1024;
pub const MAX_DOCUMENT_LENGTH: usize = 1024;
pub const MAX_REV: i64 = 1_000_000_000;
pub const CLOCK_SKEW_SECONDS: i64 = 300;
pub const DEFAULT_TTL: i64 = 900;
pub const MAX_TTL_OPEN: i64 = 24 * 60 * 60;
pub const MODES: [&str; 3] = ["panel", "window", "auto"];
pub const ACTIONS: [&str; 2] = ["open", "edit"];
pub const KEYFILE_NAME: &str = "open-token.key";

/// A token validation failure with a stable error code.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TokenError {
    pub code: &'static str,
    pub message: String,
}

impl TokenError {
    pub fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
        }
    }

    /// HTTP status the open API reports for this error code.
    pub fn status(&self) -> u16 {
        match self.code {
            "expired" | "already_consumed" => 410,
            "invalid_key" => 500,
            _ => 400,
        }
    }
}

impl std::fmt::Display for TokenError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for TokenError {}

pub fn new_nonce() -> String {
    random_token(12)
}

fn is_valid_equation_id(value: &str) -> bool {
    if value.is_empty() || value.len() > 64 || value.contains("..") {
        return false;
    }
    let mut chars = value.chars();
    match chars.next() {
        Some(first) if first.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | ':' | '-'))
}

pub fn validate_equation_id(value: Option<&str>) -> Result<String, TokenError> {
    let value = value.ok_or_else(|| TokenError::new("invalid_field", "Equation id must be a string"))?;
    if !is_valid_equation_id(value) {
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
            if text.chars().count() > MAX_DOCUMENT_LENGTH {
                return Err(TokenError::new("invalid_field", "Document path is too long"));
            }
            if text.chars().any(|c| (c as u32) < 32 || c as u32 == 0x7f) {
                return Err(TokenError::new(
                    "invalid_field",
                    "Document path contains control characters",
                ));
            }
            Ok(Some(text.to_string()))
        }
    }
}

pub fn validate_rev(value: Option<i64>) -> Result<Option<i64>, TokenError> {
    match value {
        None => Ok(None),
        Some(rev) if rev < 0 || rev > MAX_REV => Err(TokenError::new(
            "invalid_field",
            "Revision must be a non-negative integer",
        )),
        Some(rev) => Ok(Some(rev)),
    }
}

pub fn validate_mode(value: Option<&str>) -> Result<String, TokenError> {
    match value {
        None => Ok("auto".into()),
        Some(mode) if MODES.contains(&mode) => Ok(mode.to_string()),
        Some(_) => Err(TokenError::new(
            "invalid_field",
            "Mode must be 'panel', 'window' or 'auto'",
        )),
    }
}

pub fn validate_host(value: Option<&str>) -> Result<String, TokenError> {
    match value {
        None => Ok("other".into()),
        Some(host) => {
            let bytes = host.as_bytes();
            let valid = !bytes.is_empty()
                && bytes.len() <= 32
                && bytes[0].is_ascii_lowercase()
                && bytes
                    .iter()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'_' | b'-'));
            if !valid {
                return Err(TokenError::new("invalid_field", "Host tag is not valid"));
            }
            Ok(host.to_string())
        }
    }
}

pub fn validate_action(value: Option<&str>) -> Result<String, TokenError> {
    match value {
        None => Ok("open".into()),
        Some(action) if ACTIONS.contains(&action) => Ok(action.to_string()),
        Some(_) => Err(TokenError::new(
            "invalid_field",
            "Action must be 'open' or 'edit'",
        )),
    }
}

fn is_valid_nonce(value: &str) -> bool {
    let len = value.len();
    (8..=64).contains(&len)
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

/// The signed payload of an open token.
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
    /// Canonical ASCII JSON with sorted keys, identical to
    /// `json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`.
    pub fn canonical_payload(&self) -> String {
        let mut out = String::from("{");
        out.push_str("\"act\":");
        out.push_str(&json_escape_ascii(&self.action));
        if let Some(doc) = &self.document {
            out.push_str(",\"doc\":");
            out.push_str(&json_escape_ascii(doc));
        }
        if let Some(exp) = self.expires_at {
            out.push_str(&format!(",\"exp\":{exp}"));
        }
        out.push_str(",\"host\":");
        out.push_str(&json_escape_ascii(&self.host));
        out.push_str(&format!(",\"iat\":{}", self.issued_at));
        out.push_str(",\"id\":");
        out.push_str(&json_escape_ascii(&self.equation_id));
        out.push_str(",\"mode\":");
        out.push_str(&json_escape_ascii(&self.mode));
        out.push_str(",\"nonce\":");
        out.push_str(&json_escape_ascii(&self.nonce));
        if let Some(rev) = self.rev {
            out.push_str(&format!(",\"rev\":{rev}"));
        }
        out.push_str(&format!(",\"v\":{}}}", self.version));
        out
    }

    pub fn to_value(&self) -> Value {
        let mut map = Map::new();
        map.insert("v".into(), Value::from(self.version));
        map.insert("id".into(), Value::String(self.equation_id.clone()));
        map.insert("mode".into(), Value::String(self.mode.clone()));
        map.insert("host".into(), Value::String(self.host.clone()));
        map.insert("act".into(), Value::String(self.action.clone()));
        map.insert("iat".into(), Value::from(self.issued_at));
        map.insert("nonce".into(), Value::String(self.nonce.clone()));
        if let Some(doc) = &self.document {
            map.insert("doc".into(), Value::String(doc.clone()));
        }
        if let Some(rev) = self.rev {
            map.insert("rev".into(), Value::from(rev));
        }
        if let Some(exp) = self.expires_at {
            map.insert("exp".into(), Value::from(exp));
        }
        Value::Object(map)
    }

    pub fn from_value(payload: &Value) -> Result<OpenToken, TokenError> {
        let map = payload
            .as_object()
            .ok_or_else(|| TokenError::new("malformed", "Token payload is not an object"))?;
        let allowed = ["v", "id", "doc", "rev", "mode", "host", "act", "iat", "nonce", "exp"];
        if map.keys().any(|k| !allowed.contains(&k.as_str())) {
            return Err(TokenError::new("invalid_field", "Token has unknown fields"));
        }
        match map.get("v") {
            Some(Value::Number(n)) if n.as_i64() == Some(1) => {}
            _ => return Err(TokenError::new("unsupported_version", "Unsupported token version")),
        }
        let equation_id = validate_equation_id(map.get("id").and_then(|v| v.as_str()))?;
        let document = match map.get("doc") {
            None | Some(Value::Null) => None,
            Some(Value::String(s)) => validate_document(Some(s))?,
            Some(_) => return Err(TokenError::new("invalid_field", "Document path must be a string")),
        };
        let rev = match map.get("rev") {
            None | Some(Value::Null) => None,
            Some(Value::Number(n)) => match n.as_i64() {
                Some(v) => validate_rev(Some(v))?,
                None => return Err(TokenError::new("invalid_field", "Revision must be a non-negative integer")),
            },
            Some(_) => return Err(TokenError::new("invalid_field", "Revision must be a non-negative integer")),
        };
        let mode = match map.get("mode") {
            None | Some(Value::Null) => "auto".to_string(),
            Some(Value::String(s)) => validate_mode(Some(s))?,
            Some(_) => return Err(TokenError::new("invalid_field", "Mode must be 'panel', 'window' or 'auto'")),
        };
        let host = match map.get("host") {
            None | Some(Value::Null) => "other".to_string(),
            Some(Value::String(s)) => validate_host(Some(s))?,
            Some(_) => return Err(TokenError::new("invalid_field", "Host tag is not valid")),
        };
        let action = match map.get("act") {
            None | Some(Value::Null) => "open".to_string(),
            Some(Value::String(s)) => validate_action(Some(s))?,
            Some(_) => return Err(TokenError::new("invalid_field", "Action must be 'open' or 'edit'")),
        };
        let issued_at = match map.get("iat") {
            Some(Value::Number(n)) => n
                .as_i64()
                .filter(|v| *v >= 0)
                .ok_or_else(|| TokenError::new("invalid_field", "Issued-at time is not valid"))?,
            _ => return Err(TokenError::new("invalid_field", "Issued-at time is not valid")),
        };
        let expires_at = match map.get("exp") {
            None | Some(Value::Null) => None,
            Some(Value::Number(n)) => {
                let exp = n
                    .as_i64()
                    .filter(|v| *v >= 0)
                    .ok_or_else(|| TokenError::new("invalid_field", "Expiry time is not valid"))?;
                if exp <= issued_at {
                    return Err(TokenError::new("invalid_field", "Expiry must be later than the issued-at time"));
                }
                Some(exp)
            }
            Some(_) => return Err(TokenError::new("invalid_field", "Expiry time is not valid")),
        };
        let nonce = match map.get("nonce") {
            Some(Value::String(s)) if is_valid_nonce(s) => s.clone(),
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

    pub fn is_expired(&self, now: Option<f64>) -> bool {
        match self.expires_at {
            None => false,
            Some(exp) => now.unwrap_or_else(now_unix) > exp as f64,
        }
    }

    pub fn to_dict(&self) -> Value {
        let mut map = Map::new();
        map.insert("equationId".into(), Value::String(self.equation_id.clone()));
        map.insert(
            "document".into(),
            self.document.clone().map(Value::String).unwrap_or(Value::Null),
        );
        map.insert("rev".into(), self.rev.map(Value::from).unwrap_or(Value::Null));
        map.insert("mode".into(), Value::String(self.mode.clone()));
        map.insert("host".into(), Value::String(self.host.clone()));
        map.insert("action".into(), Value::String(self.action.clone()));
        map.insert("issuedAt".into(), Value::from(self.issued_at));
        map.insert(
            "expiresAt".into(),
            self.expires_at.map(Value::from).unwrap_or(Value::Null),
        );
        map.insert("nonce".into(), Value::String(self.nonce.clone()));
        map.insert("version".into(), Value::from(self.version));
        Value::Object(map)
    }
}

pub fn generate_key() -> [u8; 32] {
    let bytes = random_bytes(32);
    let mut key = [0u8; 32];
    key.copy_from_slice(&bytes);
    key
}

/// Read a 32-byte key from raw, hex or base64url text.
pub fn read_key_bytes(raw: &[u8]) -> Result<[u8; 32], TokenError> {
    if raw.len() == 32 {
        let mut key = [0u8; 32];
        key.copy_from_slice(raw);
        return Ok(key);
    }
    let text = String::from_utf8_lossy(raw);
    let stripped = text.trim();
    if stripped.len() == 64 {
        let mut key = [0u8; 32];
        let bytes = stripped.as_bytes();
        let mut ok = true;
        for i in 0..32 {
            let hi = (bytes[i * 2] as char).to_digit(16);
            let lo = (bytes[i * 2 + 1] as char).to_digit(16);
            match (hi, lo) {
                (Some(h), Some(l)) => key[i] = ((h << 4) | l) as u8,
                _ => {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            return Ok(key);
        }
    }
    if stripped.len() == 43 || stripped.len() == 44 {
        let trimmed = stripped.trim_end_matches('=');
        if let Ok(decoded) = base64url_decode(trimmed) {
            if decoded.len() == 32 {
                let mut key = [0u8; 32];
                key.copy_from_slice(&decoded);
                return Ok(key);
            }
        }
    }
    Err(TokenError::new(
        "invalid_key",
        "Open-token key file is not a 32-byte key",
    ))
}

pub fn key_path(config_path: Option<&std::path::Path>) -> std::path::PathBuf {
    match config_path {
        Some(path) => path.to_path_buf(),
        None => config_dir(true).join(KEYFILE_NAME),
    }
}

/// Return the per-user signing key, creating it with permissions limited to the current user.
pub fn load_or_create_key(path: Option<&std::path::Path>) -> Result<[u8; 32], TokenError> {
    let target = key_path(path);
    match std::fs::read(&target) {
        Ok(raw) => return read_key_bytes(&raw),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => {}
        Err(err) => {
            return Err(TokenError::new(
                "invalid_key",
                format!("Could not read signing key: {err}"),
            ))
        }
    }
    if let Some(parent) = target.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let key = generate_key();
    match std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&target)
    {
        Ok(mut file) => {
            use std::io::Write;
            if let Err(err) = file.write_all(&key) {
                let _ = std::fs::remove_file(&target);
                return Err(TokenError::new(
                    "invalid_key",
                    format!("Could not write signing key: {err}"),
                ));
            }
            let _ = file.sync_all();
            crate::util::restrict_permissions(&target, 0o600);
            Ok(key)
        }
        Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => {
            let raw = std::fs::read(&target).map_err(|e| {
                TokenError::new("invalid_key", format!("Could not read signing key: {e}"))
            })?;
            read_key_bytes(&raw)
        }
        Err(err) => Err(TokenError::new(
            "invalid_key",
            format!("Could not create signing key: {err}"),
        )),
    }
}

/// Signs and verifies open tokens with a current key and optional rotated keys.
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

    pub fn from_config(path: Option<&std::path::Path>) -> Result<Self, TokenError> {
        Ok(Self::new(load_or_create_key(path)?, &[]))
    }

    pub fn key_count(&self) -> usize {
        self.keys.len()
    }

    fn sign_bytes(&self, key: &[u8; 32], message: &[u8]) -> String {
        base64url_encode(&hmac_sha256(key, message))
    }

    pub fn mint(&self, token: &OpenToken) -> Result<String, TokenError> {
        let payload = token.canonical_payload();
        let encoded = base64url_encode(payload.as_bytes());
        let signing_input = format!("{TOKEN_VERSION}.{encoded}");
        if signing_input.len() > MAX_TOKEN_LENGTH {
            return Err(TokenError::new("too_long", "Token payload is too long"));
        }
        let signature = self.sign_bytes(&self.keys[0], signing_input.as_bytes());
        let compact = format!("{signing_input}.{signature}");
        if compact.len() > MAX_TOKEN_LENGTH {
            return Err(TokenError::new("too_long", "Token is too long"));
        }
        Ok(compact)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn mint_open(
        &self,
        equation_id: &str,
        document: Option<&str>,
        rev: Option<i64>,
        mode: &str,
        host: &str,
        action: &str,
        ttl: Option<i64>,
        now: Option<f64>,
        nonce: Option<&str>,
    ) -> Result<(String, OpenToken), TokenError> {
        let now_i = now.unwrap_or_else(now_unix) as i64;
        let token = OpenToken {
            equation_id: validate_equation_id(Some(equation_id))?,
            document: validate_document(document)?,
            rev: validate_rev(rev)?,
            mode: validate_mode(Some(mode))?,
            host: validate_host(Some(host))?,
            action: validate_action(Some(action))?,
            issued_at: now_i,
            expires_at: ttl.map(|t| now_i + t),
            nonce: nonce.map(|n| n.to_string()).unwrap_or_else(new_nonce),
            version: 1,
        };
        if let Some(exp) = token.expires_at {
            if exp <= token.issued_at {
                return Err(TokenError::new("invalid_field", "Token lifetime must be positive"));
            }
        }
        let compact = self.mint(&token)?;
        Ok((compact, token))
    }

    fn split<'a>(compact: &'a str) -> Result<(&'a str, &'a str, &'a str), TokenError> {
        if compact.len() > MAX_TOKEN_LENGTH {
            return Err(TokenError::new("too_long", "Token is too long"));
        }
        if compact.is_empty() || compact.bytes().any(|b| !(33..=126).contains(&b)) {
            return Err(TokenError::new("malformed", "Token contains invalid characters"));
        }
        let parts: Vec<&str> = compact.split('.').collect();
        if parts.len() != 3 {
            return Err(TokenError::new(
                "malformed",
                "Token must have three dot-separated parts",
            ));
        }
        if parts[0] != TOKEN_VERSION {
            return Err(TokenError::new("unsupported_version", "Unsupported token version"));
        }
        if parts[1].is_empty() || parts[2].is_empty() {
            return Err(TokenError::new("malformed", "Token is missing a payload or signature"));
        }
        Ok((parts[0], parts[1], parts[2]))
    }

    pub fn verify(
        &self,
        compact: &str,
        now: Option<f64>,
        check_expiry: bool,
    ) -> Result<OpenToken, TokenError> {
        let (version, payload_b64, signature) = Self::split(compact)?;
        let signing_input = format!("{version}.{payload_b64}");
        let sig_bytes = base64url_decode(signature)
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
        let payload_bytes = base64url_decode(payload_b64)
            .map_err(|_| TokenError::new("malformed", "Token payload is not valid base64url"))?;
        if payload_bytes.len() > MAX_PAYLOAD_BYTES {
            return Err(TokenError::new("too_long", "Token payload is too large"));
        }
        let payload: Value = serde_json::from_slice(&payload_bytes)
            .map_err(|_| TokenError::new("malformed", "Token payload is not valid JSON"))?;
        let token = OpenToken::from_value(&payload)?;
        let current = now.unwrap_or_else(now_unix);
        if token.issued_at as f64 > current + CLOCK_SKEW_SECONDS as f64 {
            return Err(TokenError::new("not_yet_valid", "Token was issued in the future"));
        }
        if check_expiry {
            if let Some(exp) = token.expires_at {
                if current > exp as f64 {
                    return Err(TokenError::new("expired", "Token has expired"));
                }
            }
        }
        Ok(token)
    }

    /// Return the payload without checking the signature (diagnostics only).
    pub fn inspect(&self, compact: &str) -> Result<Value, TokenError> {
        let (_, payload_b64, _) = Self::split(compact)?;
        let bytes = base64url_decode(payload_b64)
            .map_err(|_| TokenError::new("malformed", "Token payload is not valid base64url"))?;
        let value: Value = serde_json::from_slice(&bytes)
            .map_err(|_| TokenError::new("malformed", "Token payload is not valid JSON"))?;
        if !value.is_object() {
            return Err(TokenError::new("malformed", "Token payload is not an object"));
        }
        Ok(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn codec() -> TokenCodec {
        TokenCodec::new([7u8; 32], &[])
    }

    #[test]
    fn canonical_payload_matches_sorted_ascii_json() {
        let token = OpenToken {
            equation_id: "eq_ABC".into(),
            issued_at: 1700000000,
            nonce: "abcdefgh12345678".into(),
            document: Some("paper.docx".into()),
            rev: Some(3),
            mode: "panel".into(),
            host: "word".into(),
            action: "open".into(),
            expires_at: Some(1700000900),
            version: 1,
        };
        assert_eq!(
            token.canonical_payload(),
            "{\"act\":\"open\",\"doc\":\"paper.docx\",\"exp\":1700000900,\"host\":\"word\",\"iat\":1700000000,\"id\":\"eq_ABC\",\"mode\":\"panel\",\"nonce\":\"abcdefgh12345678\",\"rev\":3,\"v\":1}"
        );
        let minimal = OpenToken {
            document: None,
            rev: None,
            expires_at: None,
            ..token
        };
        assert_eq!(
            minimal.canonical_payload(),
            "{\"act\":\"open\",\"host\":\"word\",\"iat\":1700000000,\"id\":\"eq_ABC\",\"mode\":\"panel\",\"nonce\":\"abcdefgh12345678\",\"v\":1}"
        );
    }

    #[test]
    fn mint_verify_and_reject_tampering() {
        let codec = codec();
        let (compact, token) = codec
            .mint_open("eq_ABC", Some("paper.docx"), Some(2), "window", "word", "open", Some(900), Some(1_700_000_000.0), None)
            .unwrap();
        assert!(compact.starts_with("fq1."));
        let parsed = codec.verify(&compact, Some(1_700_000_100.0), true).unwrap();
        assert_eq!(parsed, token);
        // Tampered payload fails the signature check.
        let parts: Vec<&str> = compact.split('.').collect();
        let tampered = format!("{}.{}x.{}", parts[0], parts[1], parts[2]);
        assert_eq!(codec.verify(&tampered, None, true).unwrap_err().code, "bad_signature");
        // Expired tokens are reported as expired unless expiry is skipped.
        assert_eq!(
            codec.verify(&compact, Some(1_700_001_000.0), true).unwrap_err().code,
            "expired"
        );
        assert!(codec.verify(&compact, Some(1_700_001_000.0), false).is_ok());
        // Tokens issued in the future beyond the skew window are rejected.
        assert_eq!(
            codec.verify(&compact, Some(1_699_999_000.0), true).unwrap_err().code,
            "not_yet_valid"
        );
        // A different key does not verify.
        let other = TokenCodec::new([9u8; 32], &[]);
        assert_eq!(other.verify(&compact, None, true).unwrap_err().code, "bad_signature");
        // Rotated keys still verify.
        let rotated = TokenCodec::new([9u8; 32], &[[7u8; 32]]);
        assert!(rotated.verify(&compact, Some(1_700_000_100.0), true).is_ok());
    }

    #[test]
    fn malformed_tokens_have_stable_codes() {
        let codec = codec();
        assert_eq!(codec.verify("not-a-token", None, true).unwrap_err().code, "malformed");
        assert_eq!(codec.verify("fq2.a.b", None, true).unwrap_err().code, "unsupported_version");
        assert_eq!(codec.verify("fq1.a", None, true).unwrap_err().code, "malformed");
        assert_eq!(codec.verify("fq1.!!!.b", None, true).unwrap_err().code, "malformed");
        assert_eq!(codec.verify("fq1.YQ.YQ", None, true).unwrap_err().code, "malformed");
    }

    #[test]
    fn validation_matches_the_documented_rules() {
        assert!(validate_equation_id(Some("eq_ABC-1.2:3")).is_ok());
        assert!(validate_equation_id(Some("bad id")).is_err());
        assert!(validate_equation_id(Some("a..b")).is_err());
        assert!(validate_equation_id(None).is_err());
        assert!(validate_document(Some("paper.docx")).unwrap().is_some());
        assert!(validate_document(Some("bad\nline")).is_err());
        assert!(validate_rev(Some(-1)).is_err());
        assert!(validate_rev(Some(MAX_REV + 1)).is_err());
        assert_eq!(validate_mode(None).unwrap(), "auto");
        assert!(validate_mode(Some("fullscreen")).is_err());
        assert_eq!(validate_host(None).unwrap(), "other");
        assert!(validate_host(Some("Word")).is_err());
        assert_eq!(validate_action(None).unwrap(), "open");
        assert!(validate_action(Some("delete")).is_err());
        assert!(is_valid_nonce("nonce123"));
        assert!(!is_valid_nonce("short"));
        assert!(!is_valid_nonce("bad nonce"));
    }

    #[test]
    fn key_file_formats_and_creation() {
        let dir = std::env::temp_dir().join(format!("formularly-key-{}", crate::util::random_hex_id(6)));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("open-token.key");
        let key = load_or_create_key(Some(&path)).unwrap();
        assert_eq!(load_or_create_key(Some(&path)).unwrap(), key);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600);
        }
        // Hex and base64url key files are accepted.
        let hex_text = crate::util::hex(&[3u8; 32]);
        assert_eq!(read_key_bytes(hex_text.as_bytes()).unwrap(), [3u8; 32]);
        let b64 = base64url_encode(&[4u8; 32]);
        assert_eq!(read_key_bytes(b64.as_bytes()).unwrap(), [4u8; 32]);
        assert!(read_key_bytes(b"too short").is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn status_mapping() {
        assert_eq!(TokenError::new("expired", "").status(), 410);
        assert_eq!(TokenError::new("malformed", "").status(), 400);
        assert_eq!(TokenError::new("invalid_key", "").status(), 500);
    }
}
