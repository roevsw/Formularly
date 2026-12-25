//! Formularly equation links: `formularly://` URLs, web deep links, markers
//! and equation files.
//!
//! The forms handled here are the ones that reach the desktop shell:
//!
//! * `formularly://open?token=<token>` — signed one-time hand-off to the app;
//! * `formularly://equation/<id>?doc=...&rev=...&mode=...` — stable marker that
//!   the app resolves on the machine that holds the document;
//! * `http(s)://<host>/<path>#open=<token>` — browser fallback for Word and
//!   PowerPoint for the web, where custom URL schemes are not available;
//! * `fq1.<payload>.<signature>` — a bare compact token.
//!
//! Parsing is deliberately strict: unknown query keys, duplicate parameters,
//! credentials in URLs, control characters and oversized links are rejected so
//! a malformed link can never be interpreted as a file path or script URL. The
//! signature of a token is verified by the local service; this module only
//! checks its syntax and extracts the equation identity.

use serde_json::{json, Value};
use std::fmt;
use std::path::{Path, PathBuf};

pub const SCHEME: &str = "formularly";
pub const TOKEN_VERSION: &str = "fq1";
pub const MAX_URL_LENGTH: usize = 4096;
pub const MAX_TOKEN_LENGTH: usize = 2048;
pub const MAX_DOCUMENT_LENGTH: usize = 1024;
pub const MAX_REV: u64 = 1_000_000_000;
pub const MODES: [&str; 3] = ["panel", "window", "auto"];

/// A link or argument that failed validation. `code` is stable for API output.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LinkError {
    pub code: &'static str,
    pub message: String,
}

impl LinkError {
    pub fn new(code: &'static str, message: impl Into<String>) -> Self {
        LinkError { code, message: message.into() }
    }
}

impl fmt::Display for LinkError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for LinkError {}

fn invalid_field(message: impl Into<String>) -> LinkError {
    LinkError::new("invalid_field", message)
}

/// Where a parsed link came from.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LinkKind {
    Protocol,
    Web,
    Id,
}

impl LinkKind {
    pub fn as_str(self) -> &'static str {
        match self {
            LinkKind::Protocol => "protocol",
            LinkKind::Web => "web",
            LinkKind::Id => "id",
        }
    }
}

/// Parsed form of any accepted Formularly link. Does not verify signatures.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OpenLink {
    pub kind: LinkKind,
    pub action: String,
    pub url: String,
    pub token: Option<String>,
    pub equation_id: Option<String>,
    pub document: Option<String>,
    pub rev: Option<u64>,
    pub mode: Option<String>,
    pub web_base: Option<String>,
}

impl OpenLink {
    pub fn to_json(&self) -> Value {
        json!({
            "kind": self.kind.as_str(),
            "action": self.action,
            "url": self.url,
            "token": self.token,
            "equationId": self.equation_id,
            "document": self.document,
            "rev": self.rev,
            "mode": self.mode,
            "webBase": self.web_base,
        })
    }
}

/// What an open argument (command line, URL handler, file association) names.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum OpenTarget {
    /// A compact signed token, either bare or taken out of a link.
    Token(String),
    /// An equation identified by its id, optionally with document and revision.
    Equation {
        equation_id: String,
        document: Option<String>,
        rev: Option<u64>,
        mode: Option<String>,
    },
    /// A `.eqe`/`.fqeq` equation file.
    File(PathBuf),
}

impl OpenTarget {
    pub fn describe(&self) -> String {
        match self {
            OpenTarget::Token(_) => "token".to_string(),
            OpenTarget::Equation { equation_id, .. } => format!("equation {equation_id}"),
            OpenTarget::File(path) => format!("file {}", path.display()),
        }
    }
}

pub fn is_loopback_host(host: &str) -> bool {
    let trimmed = host.trim().trim_matches(|c| c == '[' || c == ']').to_ascii_lowercase();
    matches!(trimmed.as_str(), "localhost" | "127.0.0.1" | "::1" | "0:0:0:0:0:0:0:1")
        || trimmed.ends_with(".localhost")
}

fn hex_value(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

fn percent_decode(input: &str, plus_as_space: bool) -> Result<String, LinkError> {
    let bytes = input.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        match bytes[i] {
            b'%' => {
                if i + 2 >= bytes.len() {
                    return Err(LinkError::new("malformed", "Percent escape is incomplete"));
                }
                let hi = hex_value(bytes[i + 1]);
                let lo = hex_value(bytes[i + 2]);
                match (hi, lo) {
                    (Some(h), Some(l)) => {
                        out.push((h << 4) | l);
                        i += 3;
                    }
                    _ => return Err(LinkError::new("malformed", "Percent escape is not valid hexadecimal")),
                }
            }
            b'+' if plus_as_space => {
                out.push(b' ');
                i += 1;
            }
            byte => {
                out.push(byte);
                i += 1;
            }
        }
    }
    String::from_utf8(out).map_err(|_| invalid_field("Link text is not valid UTF-8"))
}

/// Percent-encode everything except RFC 3986 unreserved characters.
pub fn percent_encode(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for &byte in input.as_bytes() {
        let keep = byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'.' | b'_' | b'~');
        if keep {
            out.push(byte as char);
        } else {
            out.push_str(&format!("%{byte:02X}"));
        }
    }
    out
}

fn parse_query(query: &str) -> Result<Vec<(String, String)>, LinkError> {
    let mut out = Vec::new();
    if query.is_empty() {
        return Ok(out);
    }
    for pair in query.split('&') {
        if pair.is_empty() {
            continue;
        }
        let (key, value) = match pair.split_once('=') {
            Some((key, value)) => (key, value),
            None => (pair, ""),
        };
        out.push((percent_decode(key, true)?, percent_decode(value, true)?));
    }
    Ok(out)
}

fn single_params(query: &str, allowed: &[&str]) -> Result<Vec<(String, String)>, LinkError> {
    let pairs = parse_query(query)?;
    let mut out: Vec<(String, String)> = Vec::new();
    for (key, value) in pairs {
        if !allowed.contains(&key.as_str()) {
            return Err(invalid_field(format!("Unexpected link parameter '{key}'")));
        }
        if out.iter().any(|(existing, _)| existing == &key) {
            return Err(invalid_field(format!("Duplicate link parameter '{key}'")));
        }
        out.push((key, value));
    }
    Ok(out)
}

fn param<'a>(params: &'a [(String, String)], key: &str) -> Option<&'a str> {
    params.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
}

/// Validate the compact `fq1.<payload>.<signature>` token form.
pub fn check_token_syntax(token: &str) -> Result<String, LinkError> {
    let malformed = || LinkError::new("malformed", "Token is not in the fq1.<payload>.<signature> form");
    if token.len() > MAX_TOKEN_LENGTH {
        return Err(LinkError::new("too_long", "Token is too long"));
    }
    let mut parts = token.split('.');
    let version = parts.next().ok_or_else(malformed)?;
    let payload = parts.next().ok_or_else(malformed)?;
    let signature = parts.next().ok_or_else(malformed)?;
    if parts.next().is_some() || version != TOKEN_VERSION || payload.is_empty() || signature.is_empty() {
        return Err(malformed());
    }
    let valid_part = |part: &str| part.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-');
    if !valid_part(payload) || !valid_part(signature) {
        return Err(malformed());
    }
    Ok(token.to_string())
}

pub fn validate_equation_id(value: &str) -> Result<String, LinkError> {
    let bytes = value.as_bytes();
    let valid_first = bytes.first().map(|b| b.is_ascii_alphanumeric()).unwrap_or(false);
    let valid_rest = bytes
        .iter()
        .skip(1)
        .all(|&b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b':' | b'-'));
    if !valid_first || bytes.len() > 64 || !valid_rest || value.contains("..") {
        return Err(invalid_field("Equation id contains unsupported characters"));
    }
    Ok(value.to_string())
}

pub fn validate_document(value: Option<&str>) -> Result<Option<String>, LinkError> {
    let Some(document) = value else { return Ok(None) };
    if document.chars().count() > MAX_DOCUMENT_LENGTH {
        return Err(invalid_field("Document value is too long"));
    }
    if document.chars().any(|c| (c as u32) < 32 || c == '\u{7f}') {
        return Err(invalid_field("Document value contains control characters"));
    }
    Ok(Some(document.to_string()))
}

pub fn validate_rev(value: Option<i64>) -> Result<Option<u64>, LinkError> {
    let Some(rev) = value else { return Ok(None) };
    if rev < 0 || rev as u64 > MAX_REV {
        return Err(invalid_field("Revision must be a non-negative integer"));
    }
    Ok(Some(rev as u64))
}

pub fn validate_mode(value: Option<&str>) -> Result<String, LinkError> {
    match value {
        None => Ok("auto".to_string()),
        Some(mode) if MODES.contains(&mode) => Ok(mode.to_string()),
        Some(_) => Err(invalid_field("Mode must be 'panel', 'window' or 'auto'")),
    }
}

fn parse_rev_param(value: Option<&str>) -> Result<Option<u64>, LinkError> {
    let Some(raw) = value else { return Ok(None) };
    if raw.is_empty() {
        return Ok(None);
    }
    let trimmed = raw.trim();
    let digits = trimmed.strip_prefix('-').unwrap_or(trimmed);
    if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err(invalid_field("Revision must be an integer"));
    }
    let parsed: i64 = trimmed.parse().map_err(|_| invalid_field("Revision must be an integer"))?;
    validate_rev(Some(parsed))
}

fn parse_mode_param(value: Option<&str>) -> Result<Option<String>, LinkError> {
    match value {
        None | Some("") => Ok(None),
        Some(mode) => validate_mode(Some(mode)).map(Some),
    }
}

fn hostname_of(netloc: &str) -> String {
    if let Some(rest) = netloc.strip_prefix('[') {
        if let Some(end) = rest.find(']') {
            return rest[..end].to_ascii_lowercase();
        }
        return rest.to_ascii_lowercase();
    }
    netloc.split(':').next().unwrap_or("").to_ascii_lowercase()
}

struct UrlParts {
    scheme: String,
    netloc: String,
    path: String,
    query: String,
    fragment: String,
}

fn split_url(raw: &str) -> Option<UrlParts> {
    let (scheme, rest) = raw.split_once("://")?;
    let netloc_end = rest
        .char_indices()
        .find(|(_, c)| matches!(c, '/' | '?' | '#'))
        .map(|(i, _)| i)
        .unwrap_or(rest.len());
    let netloc = &rest[..netloc_end];
    let after = &rest[netloc_end..];
    let (before_fragment, fragment) = match after.split_once('#') {
        Some((a, b)) => (a, b),
        None => (after, ""),
    };
    let (path, query) = match before_fragment.split_once('?') {
        Some((a, b)) => (a, b),
        None => (before_fragment, ""),
    };
    Some(UrlParts {
        scheme: scheme.to_ascii_lowercase(),
        netloc: netloc.to_string(),
        path: path.to_string(),
        query: query.to_string(),
        fragment: fragment.to_string(),
    })
}

/// Validate an absolute `http(s)` base address and return it without trailing
/// slashes.
pub fn normalize_base(base: &str) -> Result<String, LinkError> {
    let raw = base.trim();
    if raw.is_empty() {
        return Err(invalid_field("Base URL is empty"));
    }
    let parts = split_url(raw)
        .ok_or_else(|| invalid_field("Base URL must be an absolute http(s) URL"))?;
    if (parts.scheme != "http" && parts.scheme != "https") || parts.netloc.is_empty() {
        return Err(invalid_field("Base URL must be an absolute http(s) URL"));
    }
    if parts.netloc.contains('@') {
        return Err(invalid_field("Base URL must not contain credentials"));
    }
    if !parts.query.is_empty() || !parts.fragment.is_empty() {
        return Err(invalid_field("Base URL must not contain a query or fragment"));
    }
    Ok(raw.trim_end_matches('/').to_string())
}

pub fn build_protocol_url(token: &str) -> Result<String, LinkError> {
    let compact = check_token_syntax(token)?;
    Ok(format!("{SCHEME}://open?token={}", percent_encode(&compact)))
}

pub fn build_web_url(token: &str, base: &str) -> Result<String, LinkError> {
    let compact = check_token_syntax(token)?;
    let root = normalize_base(base)?;
    Ok(format!("{root}/#open={}", percent_encode(&compact)))
}

pub fn build_id_link(
    equation_id: &str,
    document: Option<&str>,
    rev: Option<u64>,
    mode: Option<&str>,
) -> Result<String, LinkError> {
    let eq_id = validate_equation_id(equation_id)?;
    let doc = validate_document(document)?;
    let rev_value = validate_rev(rev.map(|v| v.min(i64::MAX as u64) as i64))?;
    let mode_value = match mode {
        Some(mode) => Some(validate_mode(Some(mode))?),
        None => None,
    };
    let mut query: Vec<String> = Vec::new();
    if let Some(doc) = doc {
        query.push(format!("doc={}", percent_encode(&doc)));
    }
    if let Some(rev) = rev_value {
        query.push(format!("rev={rev}"));
    }
    if let Some(mode) = mode_value {
        query.push(format!("mode={}", percent_encode(&mode)));
    }
    let suffix = if query.is_empty() { String::new() } else { format!("?{}", query.join("&")) };
    Ok(format!("{SCHEME}://equation/{}{}", percent_encode(&eq_id), suffix))
}

fn parse_protocol(raw: &str) -> Result<OpenLink, LinkError> {
    let rest = &raw[SCHEME.len() + 1..];
    let rest = rest.strip_prefix("//").unwrap_or(rest);
    let (head, tail) = match rest.split_once('/') {
        Some((head, tail)) => (head, tail),
        None => (rest, ""),
    };
    let (head, mut query) = match head.split_once('?') {
        Some((head, query)) => (head.to_string(), query.to_string()),
        None => (head.to_string(), String::new()),
    };
    let mut tail = tail.to_string();
    if let Some((before, extra)) = tail.clone().split_once('?') {
        if !query.is_empty() {
            query.push('&');
        }
        query.push_str(extra);
        tail = before.to_string();
    }
    let action = head.to_ascii_lowercase();
    if action.is_empty() {
        return Err(LinkError::new("malformed", "Formularly link has no action"));
    }
    if action == "open" {
        let params = single_params(&query, &["token", "id", "doc", "rev", "mode"])?;
        if let Some(token) = param(&params, "token") {
            if ["id", "doc", "rev", "mode"].iter().any(|k| param(&params, k).is_some()) {
                return Err(invalid_field("A token link must not carry id/doc/rev/mode"));
            }
            let token = check_token_syntax(&percent_decode(token, false)?)?;
            return Ok(OpenLink {
                kind: LinkKind::Protocol,
                action: "open".into(),
                url: raw.to_string(),
                token: Some(token),
                equation_id: None,
                document: None,
                rev: None,
                mode: None,
                web_base: None,
            });
        }
        let raw_id = param(&params, "id")
            .ok_or_else(|| LinkError::new("malformed", "Formularly link needs a token or an id"))?;
        let eq_id = validate_equation_id(&percent_decode(raw_id, false)?)?;
        let doc = match param(&params, "doc") {
            Some(doc) => validate_document(Some(&percent_decode(doc, false)?))?,
            None => None,
        };
        let rev = parse_rev_param(param(&params, "rev"))?;
        let mode = parse_mode_param(param(&params, "mode"))?;
        return Ok(OpenLink {
            kind: LinkKind::Id,
            action: "open".into(),
            url: raw.to_string(),
            token: None,
            equation_id: Some(eq_id),
            document: doc,
            rev,
            mode,
            web_base: None,
        });
    }
    if action == "equation" {
        let segments: Vec<&str> = tail.split('/').filter(|s| !s.is_empty()).collect();
        if segments.len() != 1 {
            return Err(LinkError::new("malformed", "Equation link must name exactly one equation"));
        }
        let eq_id = validate_equation_id(&percent_decode(segments[0], false)?)?;
        let params = single_params(&query, &["doc", "rev", "mode"])?;
        let doc = match param(&params, "doc") {
            Some(doc) => validate_document(Some(&percent_decode(doc, false)?))?,
            None => None,
        };
        let rev = parse_rev_param(param(&params, "rev"))?;
        let mode = parse_mode_param(param(&params, "mode"))?;
        return Ok(OpenLink {
            kind: LinkKind::Id,
            action: "equation".into(),
            url: raw.to_string(),
            token: None,
            equation_id: Some(eq_id),
            document: doc,
            rev,
            mode,
            web_base: None,
        });
    }
    Err(invalid_field(format!("Unknown formularly action '{action}'")))
}

fn parse_web(raw: &str, local_web: bool) -> Result<OpenLink, LinkError> {
    let parts = split_url(raw)
        .ok_or_else(|| LinkError::new("unsupported_scheme", "Web link must be an absolute http(s) URL"))?;
    if parts.scheme != "http" && parts.scheme != "https" {
        return Err(LinkError::new("unsupported_scheme", "Web link must be an absolute http(s) URL"));
    }
    if parts.netloc.is_empty() {
        return Err(LinkError::new("unsupported_scheme", "Web link must be an absolute http(s) URL"));
    }
    if parts.netloc.contains('@') {
        return Err(invalid_field("Web link must not contain credentials"));
    }
    let host = hostname_of(&parts.netloc);
    if local_web && !is_loopback_host(&host) {
        return Err(invalid_field("Deep link must point at the local Formularly service"));
    }

    let mut token: Option<String> = None;
    if !parts.fragment.is_empty() {
        let fragment = &parts.fragment;
        if fragment.starts_with("open=") || fragment.starts_with("token=") {
            let value = fragment.split_once('=').map(|(_, v)| v).unwrap_or("");
            token = Some(percent_decode(value, false)?);
        } else if fragment.contains("open=") || fragment.contains("token=") {
            let pairs = parse_query(fragment)?;
            if let Some((_, value)) = pairs.iter().find(|(k, _)| k == "open") {
                token = Some(value.clone());
            } else if let Some((_, value)) = pairs.iter().find(|(k, _)| k == "token") {
                token = Some(value.clone());
            }
        }
    }
    if token.is_none() && !parts.query.is_empty() {
        let pairs = parse_query(&parts.query)?;
        let open_values: Vec<&String> = pairs.iter().filter(|(k, _)| k == "open").map(|(_, v)| v).collect();
        let token_values: Vec<&String> = pairs.iter().filter(|(k, _)| k == "token").map(|(_, v)| v).collect();
        let values = if !open_values.is_empty() { open_values } else { token_values };
        if values.len() > 1 {
            return Err(invalid_field("Duplicate open token in link"));
        }
        if let Some(value) = values.first() {
            token = Some((*value).clone());
        }
    }
    let token = token.ok_or_else(|| LinkError::new("malformed", "Web link does not contain an open token"))?;
    let compact = check_token_syntax(&token)?;
    let base = format!("{}://{}{}", parts.scheme, parts.netloc, parts.path)
        .trim_end_matches('/')
        .to_string();
    Ok(OpenLink {
        kind: LinkKind::Web,
        action: "open".into(),
        url: raw.to_string(),
        token: Some(compact),
        equation_id: None,
        document: None,
        rev: None,
        mode: None,
        web_base: Some(base),
    })
}

/// Parse a `formularly://` or web deep link. Does not verify the signature.
pub fn parse_link(url: &str, local_web: bool) -> Result<OpenLink, LinkError> {
    let raw = url.trim();
    if raw.is_empty() {
        return Err(LinkError::new("malformed", "Link is empty"));
    }
    if raw.chars().count() > MAX_URL_LENGTH {
        return Err(LinkError::new("too_long", "Link is too long"));
    }
    if raw.chars().any(|c| (c as u32) < 32 || c == '\u{7f}') {
        return Err(LinkError::new("malformed", "Link contains control characters"));
    }
    let lower = raw.to_ascii_lowercase();
    if lower.starts_with(&format!("{SCHEME}:")) {
        return parse_protocol(raw);
    }
    if lower.starts_with("http://") || lower.starts_with("https://") {
        return parse_web(raw, local_web);
    }
    Err(LinkError::new(
        "unsupported_scheme",
        "Only formularly:// and http(s) links are accepted",
    ))
}

/// Accept a bare compact token or a link; return `(token, link)`.
pub fn parse_token_or_link(value: &str, local_web: bool) -> Result<(Option<String>, Option<OpenLink>), LinkError> {
    let raw = value.trim();
    if raw.is_empty() {
        return Err(LinkError::new("malformed", "Empty token or link"));
    }
    if raw.starts_with(&format!("{TOKEN_VERSION}.")) {
        return Ok((Some(check_token_syntax(raw)?), None));
    }
    let link = parse_link(raw, local_web)?;
    Ok((link.token.clone(), Some(link)))
}

/// Classify one open argument from the command line, the URL handler or a file
/// manager. `file_exists` is injected so callers can keep the filesystem
/// boundary explicit.
pub fn classify_open_argument(
    arg: &str,
    file_exists: impl Fn(&Path) -> bool,
) -> Result<OpenTarget, LinkError> {
    let raw = arg.trim();
    if raw.is_empty() {
        return Err(LinkError::new("malformed", "Empty argument"));
    }
    if raw.chars().any(|c| (c as u32) < 32 || c == '\u{7f}') {
        return Err(LinkError::new("malformed", "Argument contains control characters"));
    }
    let lower = raw.to_ascii_lowercase();
    if raw.starts_with(&format!("{TOKEN_VERSION}.")) {
        return Ok(OpenTarget::Token(check_token_syntax(raw)?));
    }
    if lower.starts_with(&format!("{SCHEME}:")) || lower.starts_with("http://") || lower.starts_with("https://") {
        let link = parse_link(raw, false)?;
        if let Some(token) = link.token {
            return Ok(OpenTarget::Token(token));
        }
        if let Some(equation_id) = link.equation_id {
            return Ok(OpenTarget::Equation {
                equation_id,
                document: link.document,
                rev: link.rev,
                mode: link.mode,
            });
        }
        return Err(LinkError::new("malformed", "Link does not name an equation"));
    }
    let path = PathBuf::from(raw);
    if file_exists(&path) {
        return Ok(OpenTarget::File(path));
    }
    if lower.ends_with(".eqe") || lower.ends_with(".fqeq") {
        return Err(LinkError::new("not_found", format!("Equation file not found: {raw}")));
    }
    Err(LinkError::new(
        "invalid_argument",
        format!("Not a Formularly link or equation file: {raw}"),
    ))
}

/// True when an argument looks like something the shell can open (used for
/// positional command-line arguments).
pub fn looks_like_open_argument(arg: &str) -> bool {
    let lower = arg.trim().to_ascii_lowercase();
    lower.starts_with("formularly:")
        || lower.starts_with("http://")
        || lower.starts_with("https://")
        || lower.starts_with("fq1.")
        || lower.ends_with(".eqe")
        || lower.ends_with(".fqeq")
}

#[cfg(test)]
mod tests {
    use super::*;

    const TOKEN: &str = "fq1.eyJ2IjoxfQ.c2lnb6F0dXJl";

    #[test]
    fn builds_and_parses_protocol_token_links() {
        let url = build_protocol_url(TOKEN).unwrap();
        assert_eq!(url, format!("formularly://open?token={TOKEN}"));
        let link = parse_link(&url, false).unwrap();
        assert_eq!(link.kind, LinkKind::Protocol);
        assert_eq!(link.action, "open");
        assert_eq!(link.token.as_deref(), Some(TOKEN));
        assert!(link.equation_id.is_none());
    }

    #[test]
    fn parses_double_slash_and_encoded_tokens() {
        let raw = format!("formularly://open?token=fq1.eyJ2IjoxfQ.c2lnb6%460dXJl");
        let link = parse_link(&raw, false).unwrap();
        assert_eq!(link.token.as_deref(), Some(TOKEN));
        let plain = format!("formularly:open?token={TOKEN}");
        assert_eq!(parse_link(&plain, false).unwrap().token.as_deref(), Some(TOKEN));
    }

    #[test]
    fn rejects_token_links_with_extra_parameters() {
        let raw = format!("formularly://open?token={TOKEN}&id=eq_123");
        let error = parse_link(&raw, false).unwrap_err();
        assert_eq!(error.code, "invalid_field");
        assert!(error.message.contains("must not carry"));
    }

    #[test]
    fn rejects_unknown_and_duplicate_parameters() {
        let unknown = format!("formularly://open?token={TOKEN}&color=red");
        assert_eq!(parse_link(&unknown, false).unwrap_err().message, "Unexpected link parameter 'color'");
        let duplicate = format!("formularly://open?token={TOKEN}&token={TOKEN}");
        assert_eq!(parse_link(&duplicate, false).unwrap_err().message, "Duplicate link parameter 'token'");
    }

    #[test]
    fn rejects_malformed_tokens() {
        for bad in ["fq1.auth", "fq2.a.b", "fq1..sig", "fq1.a.b.c", "fq1.a+b.c", ""] {
            let raw = format!("formularly://open?token={bad}");
            assert!(parse_link(&raw, false).is_err(), "expected rejection for {bad:?}");
        }
        assert!(check_token_syntax("fq1.abc.def").is_ok());
        assert!(check_token_syntax(&format!("fq1.{}.sig", "a".repeat(2100))).is_err());
    }

    #[test]
    fn parses_equation_links_with_document_and_mode() {
        let link = parse_link(
            "formularly://equation/eq_ABC123?doc=My%20Paper.docx&rev=7&mode=window",
            false,
        )
        .unwrap();
        assert_eq!(link.kind, LinkKind::Id);
        assert_eq!(link.action, "equation");
        assert_eq!(link.equation_id.as_deref(), Some("eq_ABC123"));
        assert_eq!(link.document.as_deref(), Some("My Paper.docx"));
        assert_eq!(link.rev, Some(7));
        assert_eq!(link.mode.as_deref(), Some("window"));

        let open = parse_link("formularly://open?id=eq_ABC123&mode=panel", false).unwrap();
        assert_eq!(open.action, "open");
        assert_eq!(open.equation_id.as_deref(), Some("eq_ABC123"));
        assert_eq!(open.mode.as_deref(), Some("panel"));
    }

    #[test]
    fn build_id_link_round_trips() {
        let url = build_id_link("eq_ABC123", Some("a b.docx"), Some(3), Some("panel")).unwrap();
        assert_eq!(url, "formularly://equation/eq_ABC123?doc=a%20b.docx&rev=3&mode=panel");
        let link = parse_link(&url, false).unwrap();
        assert_eq!(link.equation_id.as_deref(), Some("eq_ABC123"));
        assert_eq!(link.document.as_deref(), Some("a b.docx"));
        assert_eq!(link.rev, Some(3));
        assert_eq!(link.mode.as_deref(), Some("panel"));
    }

    #[test]
    fn rejects_bad_equation_links() {
        for url in [
            "formularly://equation/",
            "formularly://equation/..",
            "formularly://equation/-bad",
            "formularly://equation/eq_1/extra",
            "formularly://open",
            "formularly://open?id=",
            "formularly://open?id=eq_1&mode=fullscreen",
            "formularly://open?id=eq_1&rev=-1",
            "formularly://open?id=eq_1&rev=abc",
            "formularly://open?id=eq_1&rev=1000000001",
            "formularly://save?token=x",
        ] {
            assert!(parse_link(url, false).is_err(), "expected rejection for {url}");
        }
        assert_eq!(validate_equation_id("eq_ABC123").unwrap(), "eq_ABC123");
        assert!(validate_equation_id("a".repeat(65).as_str()).is_err());
        assert_eq!(validate_mode(None).unwrap(), "auto");
        assert_eq!(validate_mode(Some("window")).unwrap(), "window");
        assert_eq!(validate_rev(Some(0)).unwrap(), Some(0));
    }

    #[test]
    fn rejects_control_characters_and_oversized_links() {
        assert_eq!(parse_link("formularly://open?token=fq1.a.b\u{1}", false).unwrap_err().code, "malformed");
        let long = format!("formularly://open?token={}", "a".repeat(MAX_URL_LENGTH + 10));
        assert_eq!(parse_link(&long, false).unwrap_err().code, "too_long");
        assert_eq!(parse_link("", false).unwrap_err().code, "malformed");
        assert_eq!(parse_link("ftp://example/x", false).unwrap_err().code, "unsupported_scheme");
    }

    #[test]
    fn parses_web_deep_links() {
        let raw = format!("https://localhost:8443/app/#open={TOKEN}");
        let link = parse_link(&raw, true).unwrap();
        assert_eq!(link.kind, LinkKind::Web);
        assert_eq!(link.token.as_deref(), Some(TOKEN));
        assert_eq!(link.web_base.as_deref(), Some("https://localhost:8443/app"));

        let query = format!("http://127.0.0.1:8000/?open={TOKEN}");
        assert_eq!(parse_link(&query, true).unwrap().token.as_deref(), Some(TOKEN));

        let non_local = format!("https://example.com/#open={TOKEN}");
        assert_eq!(parse_link(&non_local, true).unwrap_err().code, "invalid_field");
        assert!(parse_link(&non_local, false).is_ok());

        let credentials = format!("https://user@example.com/#open={TOKEN}");
        assert_eq!(parse_link(&credentials, false).unwrap_err().message, "Web link must not contain credentials");

        let duplicate = format!("http://localhost:8000/?open={TOKEN}&open={TOKEN}");
        assert_eq!(parse_link(&duplicate, false).unwrap_err().message, "Duplicate open token in link");

        assert_eq!(
            parse_link("https://localhost:8000/", false).unwrap_err().message,
            "Web link does not contain an open token"
        );
    }

    #[test]
    fn builds_web_urls_and_normalises_bases() {
        let url = build_web_url(TOKEN, "http://127.0.0.1:8000/").unwrap();
        assert_eq!(url, format!("http://127.0.0.1:8000/#open={TOKEN}"));
        assert_eq!(normalize_base("https://localhost:8443/").unwrap(), "https://localhost:8443");
        assert_eq!(normalize_base("http://127.0.0.1:8000").unwrap(), "http://127.0.0.1:8000");
        assert!(normalize_base("ftp://host").is_err());
        assert!(normalize_base("http://user@host").is_err());
        assert!(normalize_base("http://host/?x=1").is_err());
        assert!(normalize_base("").is_err());
        assert!(build_web_url("bad", "http://localhost:8000").is_err());
    }

    #[test]
    fn parses_bare_tokens_and_links() {
        let (token, link) = parse_token_or_link(TOKEN, false).unwrap();
        assert_eq!(token.as_deref(), Some(TOKEN));
        assert!(link.is_none());
        let (token, link) = parse_token_or_link(&format!("formularly://open?token={TOKEN}"), false).unwrap();
        assert_eq!(token.as_deref(), Some(TOKEN));
        assert!(link.is_some());
        assert!(parse_token_or_link("  ", false).is_err());
    }

    #[test]
    fn extracts_loopback_hosts() {
        assert!(is_loopback_host("localhost"));
        assert!(is_loopback_host("127.0.0.1"));
        assert!(is_loopback_host("[::1]"));
        assert!(is_loopback_host("app.localhost"));
        assert!(!is_loopback_host("example.com"));
        assert!(!is_loopback_host("127.0.0.2"));
    }

    #[test]
    fn percent_encoding_round_trips() {
        let encoded = percent_encode("a b/c?d=e&f");
        assert_eq!(encoded, "a%20b%2Fc%3Fd%3De%26f");
        assert_eq!(percent_decode(&encoded, false).unwrap(), "a b/c?d=e&f");
        assert_eq!(percent_decode("a+b", true).unwrap(), "a b");
        assert_eq!(percent_decode("a+b", false).unwrap(), "a+b");
        assert!(percent_decode("%zz", false).is_err());
        assert!(percent_decode("%2", false).is_err());
    }

    #[test]
    fn classifies_open_arguments() {
        let exists = |p: &Path| p == Path::new("/tmp/equation.eqe");
        assert_eq!(
            classify_open_argument(TOKEN, exists).unwrap(),
            OpenTarget::Token(TOKEN.to_string())
        );
        assert_eq!(
            classify_open_argument(&format!("formularly://open?token={TOKEN}"), exists).unwrap(),
            OpenTarget::Token(TOKEN.to_string())
        );
        assert_eq!(
            classify_open_argument("formularly://equation/eq_1?doc=d.docx&rev=2&mode=window", exists).unwrap(),
            OpenTarget::Equation {
                equation_id: "eq_1".into(),
                document: Some("d.docx".into()),
                rev: Some(2),
                mode: Some("window".into()),
            }
        );
        assert_eq!(
            classify_open_argument("/tmp/equation.eqe", exists).unwrap(),
            OpenTarget::File(PathBuf::from("/tmp/equation.eqe"))
        );
        assert_eq!(
            classify_open_argument("/tmp/missing.eqe", exists).unwrap_err().code,
            "not_found"
        );
        assert_eq!(
            classify_open_argument("not a link", exists).unwrap_err().code,
            "invalid_argument"
        );
        assert!(looks_like_open_argument("formularly://open?token=x"));
        assert!(looks_like_open_argument("C:\\docs\\eq.EQE"));
        assert!(!looks_like_open_argument("--port"));
    }

    #[test]
    fn link_json_shape() {
        let link = parse_link(&format!("formularly://open?token={TOKEN}"), false).unwrap();
        let json = link.to_json();
        assert_eq!(json["kind"], "protocol");
        assert_eq!(json["action"], "open");
        assert_eq!(json["token"], TOKEN);
        assert!(json["equationId"].is_null());
    }
}
