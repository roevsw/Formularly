//! `formularly://` links, origin matching and loopback checks.

use crate::tokens::{
    validate_document, validate_equation_id, validate_host, validate_mode, validate_rev, TokenError,
    TokenCodec, TOKEN_VERSION,
};
use crate::util::{percent_encode, parse_query, percent_decode};

pub const SCHEME: &str = "formularly";
pub const MAX_URL_LENGTH: usize = 4096;

/// Loopback host names accepted by the local service.
pub fn is_loopback_host(host: &str) -> bool {
    let h = host.trim().trim_start_matches('[').trim_end_matches(']').to_ascii_lowercase();
    if h.is_empty() {
        return false;
    }
    matches!(h.as_str(), "localhost" | "127.0.0.1" | "::1" | "0:0:0:0:0:0:0:1")
        || h.ends_with(".localhost")
}

/// Match an `Origin` header against a pattern list where `*` matches any
/// run of characters (for example `http://localhost:*`).
pub fn origin_matches(origin: &str, patterns: &[String]) -> bool {
    patterns.iter().any(|pattern| wildcard_match(pattern, origin))
}

pub fn wildcard_match(pattern: &str, text: &str) -> bool {
    let parts: Vec<&str> = pattern.split('*').collect();
    if parts.len() == 1 {
        return pattern == text;
    }
    let mut rest = text;
    if let Some(first) = parts.first() {
        if !rest.starts_with(first) {
            return false;
        }
        rest = &rest[first.len()..];
    }
    for (index, part) in parts.iter().enumerate().skip(1) {
        if index == parts.len() - 1 {
            return rest.ends_with(part);
        }
        match rest.find(part) {
            Some(pos) => rest = &rest[pos + part.len()..],
            None => return false,
        }
    }
    true
}

/// Validate and normalise an absolute `http(s)` base URL without query or
/// credentials.
pub fn normalize_base(base: &str) -> Result<String, TokenError> {
    let raw = base.trim();
    if raw.is_empty() {
        return Err(TokenError::new("invalid_field", "Base URL is empty"));
    }
    let (scheme, rest) = raw
        .split_once("://")
        .ok_or_else(|| TokenError::new("invalid_field", "Base URL must be an absolute http(s) URL"))?;
    if scheme != "http" && scheme != "https" {
        return Err(TokenError::new("invalid_field", "Base URL must be an absolute http(s) URL"));
    }
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    if authority.is_empty() {
        return Err(TokenError::new("invalid_field", "Base URL must be an absolute http(s) URL"));
    }
    if authority.contains('@') {
        return Err(TokenError::new("invalid_field", "Base URL must not contain credentials"));
    }
    if rest.contains('?') || rest.contains('#') {
        return Err(TokenError::new("invalid_field", "Base URL must not contain a query or fragment"));
    }
    Ok(raw.trim_end_matches('/').to_string())
}

fn check_token_syntax(token: &str) -> Result<&str, TokenError> {
    let parts: Vec<&str> = token.split('.').collect();
    if parts.len() != 3 || parts[0] != TOKEN_VERSION || parts[1].is_empty() || parts[2].is_empty() {
        return Err(TokenError::new("malformed", "Token is not a signed open token"));
    }
    if !token.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'_')) {
        return Err(TokenError::new("malformed", "Token contains invalid characters"));
    }
    Ok(token)
}

pub fn build_protocol_url(token: &str, action: &str) -> Result<String, TokenError> {
    if action != "open" {
        return Err(TokenError::new("invalid_field", "Only the 'open' protocol action is supported"));
    }
    let compact = check_token_syntax(token)?;
    Ok(format!("{SCHEME}://{action}?token={}", percent_encode(compact)))
}

pub fn build_web_url(token: &str, base: &str) -> Result<String, TokenError> {
    let compact = check_token_syntax(token)?;
    let root = normalize_base(base)?;
    Ok(format!("{root}/#open={}", percent_encode(compact)))
}

pub fn build_id_link(
    equation_id: &str,
    document: Option<&str>,
    rev: Option<i64>,
    mode: Option<&str>,
) -> Result<String, TokenError> {
    let eq_id = validate_equation_id(Some(equation_id))?;
    let doc = validate_document(document)?;
    let rev_v = validate_rev(rev)?;
    let mode_v = match mode {
        Some(m) => Some(validate_mode(Some(m))?),
        None => None,
    };
    let mut query = Vec::new();
    if let Some(doc) = doc {
        query.push(format!("doc={}", percent_encode(&doc)));
    }
    if let Some(rev) = rev_v {
        query.push(format!("rev={rev}"));
    }
    if let Some(mode) = mode_v {
        query.push(format!("mode={}", percent_encode(&mode)));
    }
    let suffix = if query.is_empty() {
        String::new()
    } else {
        format!("?{}", query.join("&"))
    };
    Ok(format!(
        "{SCHEME}://equation/{}{suffix}",
        percent_encode(&eq_id)
    ))
}

/// A parsed `formularly://open?token=...` or `formularly://equation/<id>`
/// link, or a bare token.
#[derive(Debug, Clone, PartialEq)]
pub struct ParsedLink {
    pub kind: String,
    pub action: String,
    pub url: String,
    pub token: Option<String>,
    pub equation_id: Option<String>,
    pub document: Option<String>,
    pub rev: Option<i64>,
    pub mode: Option<String>,
}

/// Parse the forms an operator or document can hand to the application:
/// a signed token, `formularly://open?token=...`, `formularly://equation/<id>`
/// with optional `doc`/`rev`/`mode`, or `http(s)://.../#open=<token>`.
pub fn parse_open_link(raw: &str) -> Result<ParsedLink, TokenError> {
    let text = raw.trim().trim_matches('"').trim_matches('\'').trim();
    if text.is_empty() {
        return Err(TokenError::new("malformed", "Link is empty"));
    }
    if text.len() > MAX_URL_LENGTH {
        return Err(TokenError::new("too_long", "Link is too long"));
    }
    if text.chars().any(|c| (c as u32) < 0x20 || c as u32 == 0x7f) {
        return Err(TokenError::new("malformed", "Link contains control characters"));
    }
    if text.starts_with(&format!("{TOKEN_VERSION}.")) {
        check_token_syntax(text)?;
        return Ok(ParsedLink {
            kind: "token".into(),
            action: "open".into(),
            url: build_protocol_url(text, "open")?,
            token: Some(text.to_string()),
            equation_id: None,
            document: None,
            rev: None,
            mode: None,
        });
    }
    if let Some(rest) = text.strip_prefix("formularly://").or_else(|| text.strip_prefix("FORMULARLY://")) {
        let (authority, tail) = match rest.find(['?', '/']) {
            Some(pos) => (&rest[..pos], &rest[pos..]),
            None => (rest, ""),
        };
        let action = authority.to_ascii_lowercase();
        if action == "open" || action == "edit" {
            let query = tail.trim_start_matches('?');
            if tail.contains('/') && !tail.starts_with('?') {
                return Err(TokenError::new("invalid_url", "Unexpected path in open link"));
            }
            let mut token: Option<String> = None;
            for (key, value) in parse_query(query) {
                match key.as_str() {
                    "token" => {
                        if token.is_some() {
                            return Err(TokenError::new("duplicate_parameter", "Parameter 'token' is given more than once"));
                        }
                        token = Some(value);
                    }
                    "id" => {
                        // identifier form: formularly://open?id=<equation id>
                        return parse_id_form(&value, query);
                    }
                    _ => return Err(TokenError::new("unknown_parameter", format!("Unknown parameter(s): {key}"))),
                }
            }
            let token = token.ok_or_else(|| TokenError::new("missing_parameter", "Missing 'token' parameter"))?;
            check_token_syntax(&token)?;
            return Ok(ParsedLink {
                kind: "protocol".into(),
                action: "open".into(),
                url: text.to_string(),
                token: Some(token),
                equation_id: None,
                document: None,
                rev: None,
                mode: None,
            });
        }
        if action == "equation" {
            let path = tail.split('?').next().unwrap_or("");
            let id = percent_decode(path.trim_start_matches('/'));
            if id.is_empty() || id.contains('/') {
                return Err(TokenError::new("invalid_field", "Equation id is missing"));
            }
            let query = tail.split_once('?').map(|(_, q)| q).unwrap_or("");
            let mut document = None;
            let mut rev = None;
            let mut mode = None;
            for (key, value) in parse_query(query) {
                match key.as_str() {
                    "doc" => document = Some(value),
                    "rev" => {
                        let parsed: i64 = value
                            .parse()
                            .map_err(|_| TokenError::new("invalid_field", "Revision must be a non-negative integer"))?;
                        rev = Some(parsed);
                    }
                    "mode" => mode = Some(value),
                    _ => return Err(TokenError::new("unknown_parameter", format!("Unknown parameter(s): {key}"))),
                }
            }
            let eq_id = validate_equation_id(Some(&id))?;
            let doc = validate_document(document.as_deref())?;
            let rev_v = validate_rev(rev)?;
            let mode_v = match mode {
                Some(m) => Some(validate_mode(Some(&m))?),
                None => None,
            };
            return Ok(ParsedLink {
                kind: "id".into(),
                action: "equation".into(),
                url: text.to_string(),
                token: None,
                equation_id: Some(eq_id),
                document: doc,
                rev: rev_v,
                mode: mode_v,
            });
        }
        return Err(TokenError::new(
            "invalid_action",
            "Unknown Formularly link action; expected 'open' or 'equation'",
        ));
    }
    if text.starts_with("http://") || text.starts_with("https://") {
        let (_, fragment) = text
            .split_once('#')
            .ok_or_else(|| TokenError::new("malformed", "Web link has no #open fragment"))?;
        if let Some(token) = fragment.strip_prefix("open=") {
            let token = percent_decode(token);
            check_token_syntax(&token)?;
            return Ok(ParsedLink {
                kind: "web".into(),
                action: "open".into(),
                url: text.to_string(),
                token: Some(token),
                equation_id: None,
                document: None,
                rev: None,
                mode: None,
            });
        }
        return Err(TokenError::new("malformed", "Web link does not carry an open token"));
    }
    Err(TokenError::new("malformed", "Unsupported link"))
}

fn parse_id_form(id: &str, query: &str) -> Result<ParsedLink, TokenError> {
    let eq_id = validate_equation_id(Some(id))?;
    let mut document = None;
    let mut rev = None;
    let mut mode = None;
    for (key, value) in parse_query(query) {
        match key.as_str() {
            "id" => {}
            "doc" => document = Some(value),
            "rev" => {
                let parsed: i64 = value
                    .parse()
                    .map_err(|_| TokenError::new("invalid_field", "Revision must be a non-negative integer"))?;
                rev = Some(parsed);
            }
            "mode" => mode = Some(value),
            _ => return Err(TokenError::new("unknown_parameter", format!("Unknown parameter(s): {key}"))),
        }
    }
    let doc = validate_document(document.as_deref())?;
    let rev_v = validate_rev(rev)?;
    let mode_v = match mode {
        Some(m) => Some(validate_mode(Some(&m))?),
        None => None,
    };
    Ok(ParsedLink {
        kind: "id".into(),
        action: "equation".into(),
        url: format!("{SCHEME}://equation/{}", percent_encode(&eq_id)),
        token: None,
        equation_id: Some(eq_id),
        document: doc,
        rev: rev_v,
        mode: mode_v,
    })
}

/// Verify a token with a codec and return its payload (diagnostic helper).
pub fn inspect_token(codec: &TokenCodec, token: &str) -> Result<serde_json::Value, TokenError> {
    let _ = codec;
    let parsed = check_token_syntax(token)?;
    let payload_b64 = parsed.split('.').nth(1).unwrap_or("");
    let bytes = crate::util::base64url_decode(payload_b64)
        .map_err(|_| TokenError::new("malformed", "Token payload is not valid base64url"))?;
    serde_json::from_slice(&bytes).map_err(|_| TokenError::new("malformed", "Token payload is not valid JSON"))
}

/// Validate that a hostname used in the `Host` header is local or matches the
/// configured bind host.
pub fn host_header_allowed(host_header: &str, configured_host: &str) -> bool {
    if host_header.is_empty() {
        return true;
    }
    let hostname = if host_header.starts_with('[') {
        host_header
            .split_once(']')
            .map(|(h, _)| h.trim_start_matches('['))
            .unwrap_or(host_header)
    } else {
        host_header.split(':').next().unwrap_or(host_header)
    };
    is_loopback_host(hostname) || hostname == configured_host
}

/// Validate a host tag for tokens and links.
pub fn validated_host(host: &str) -> Result<String, TokenError> {
    validate_host(Some(host))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wildcard_origin_patterns() {
        let patterns: Vec<String> = crate::settings::DEFAULT_ALLOWED_ORIGINS
            .iter()
            .map(|s| s.to_string())
            .collect();
        assert!(origin_matches("http://localhost:3000", &patterns));
        assert!(origin_matches("https://127.0.0.1:8443", &patterns));
        assert!(origin_matches("null", &patterns));
        assert!(!origin_matches("https://evil.example", &patterns));
        assert!(wildcard_match("https://app.example", "https://app.example"));
        assert!(!wildcard_match("https://app.example", "https://app.example.evil"));
    }

    #[test]
    fn loopback_hosts() {
        assert!(is_loopback_host("127.0.0.1"));
        assert!(is_loopback_host("localhost"));
        assert!(is_loopback_host("[::1]"));
        assert!(is_loopback_host("app.localhost"));
        assert!(!is_loopback_host("evil.example"));
        assert!(!is_loopback_host(""));
    }

    #[test]
    fn links_round_trip() {
        let token = "fq1.eyJ2IjoxfQ.c2ln";
        let url = build_protocol_url(token, "open").unwrap();
        assert_eq!(url, "formularly://open?token=fq1.eyJ2IjoxfQ.c2ln");
        let parsed = parse_open_link(&url).unwrap();
        assert_eq!(parsed.token.as_deref(), Some(token));
        let web = build_web_url(token, "http://127.0.0.1:8000/").unwrap();
        assert_eq!(web, "http://127.0.0.1:8000/#open=fq1.eyJ2IjoxfQ.c2ln");
        assert_eq!(parse_open_link(&web).unwrap().token.as_deref(), Some(token));
        let id_link = build_id_link("eq_ABC", Some("a b.docx"), Some(3), Some("window")).unwrap();
        assert_eq!(id_link, "formularly://equation/eq_ABC?doc=a%20b.docx&rev=3&mode=window");
        let parsed = parse_open_link(&id_link).unwrap();
        assert_eq!(parsed.equation_id.as_deref(), Some("eq_ABC"));
        assert_eq!(parsed.document.as_deref(), Some("a b.docx"));
        assert_eq!(parsed.rev, Some(3));
        assert_eq!(parsed.mode.as_deref(), Some("window"));
    }

    #[test]
    fn bad_links_are_rejected() {
        assert!(parse_open_link("").is_err());
        assert!(parse_open_link("formularly://nope?x=1").is_err());
        assert!(parse_open_link("formularly://open").is_err());
        assert!(parse_open_link("formularly://open?token=a&token=b").is_err());
        assert!(parse_open_link("formularly://open?token=x&extra=1").is_err());
        assert!(parse_open_link("https://example.com/").is_err());
        assert!(normalize_base("ftp://x").is_err());
        assert!(normalize_base("http://user@host").is_err());
    }

    #[test]
    fn host_header_check() {
        assert!(host_header_allowed("localhost:8000", "127.0.0.1"));
        assert!(host_header_allowed("127.0.0.1:8000", "127.0.0.1"));
        assert!(host_header_allowed("[::1]:8000", "127.0.0.1"));
        assert!(host_header_allowed("myhost:8000", "myhost"));
        assert!(!host_header_allowed("evil.example", "127.0.0.1"));
    }
}
