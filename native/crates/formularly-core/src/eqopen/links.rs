//! Formularly equation links: `formularly://` URLs, web deep links and markers.
//!
//! Every place a document can carry a clickable reference to an equation uses
//! the forms parsed here:
//!
//! * `formularly://open?token=<token>` — signed one-time hand-off to the app;
//! * `formularly://equation/<id>?doc=...&rev=...&mode=...` — a stable marker
//!   that the app resolves on the machine that holds the document;
//! * `http(s)://<host>/<path>#open=<token>` — browser fallback for Word and
//!   PowerPoint for the web, where custom URL schemes are not available;
//! * `formularly:eq:<id>` — compact marker stored in alt text or shape tags.

use super::tokens::{validate_document, validate_equation_id, validate_mode, validate_rev, TokenError, TOKEN_VERSION};

pub const SCHEME: &str = "formularly";
pub const MAX_URL_LENGTH: usize = 4096;
pub const ALT_TEXT_PREFIX: &str = "Formularly equation ";
pub const MARKER_PREFIX: &str = "formularly:eq:";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OpenLink {
    /// `protocol`, `web` or `id`.
    pub kind: String,
    /// `open` or `equation`.
    pub action: String,
    pub url: String,
    pub token: Option<String>,
    pub equation_id: Option<String>,
    pub document: Option<String>,
    pub rev: Option<i64>,
    pub mode: Option<String>,
    pub web_base: Option<String>,
}

impl OpenLink {
    pub fn to_json(&self) -> serde_json::Value {
        serde_json::json!({
            "kind": self.kind,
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

fn is_unreserved(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-' | b'~')
}

/// Percent-encode a string the way `encodeURIComponent` / `quote(s, safe='')` does.
pub fn percent_encode(text: &str) -> String {
    let mut out = String::new();
    for &byte in text.as_bytes() {
        if is_unreserved(byte) {
            out.push(byte as char);
        } else {
            out.push_str(&format!("%{:02X}", byte));
        }
    }
    out
}

fn hex_value(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

/// Decode percent escapes; invalid escapes are kept verbatim and invalid UTF-8
/// is rejected.  `plus_as_space` applies form-urlencoded rules.
pub fn percent_decode(text: &str, plus_as_space: bool) -> Result<String, TokenError> {
    let bytes = text.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        let b = bytes[i];
        if b == b'%' && i + 2 < bytes.len() {
            if let (Some(hi), Some(lo)) = (hex_value(bytes[i + 1]), hex_value(bytes[i + 2])) {
                out.push((hi << 4) | lo);
                i += 3;
                continue;
            }
        }
        if b == b'+' && plus_as_space {
            out.push(b' ');
        } else {
            out.push(b);
        }
        i += 1;
    }
    String::from_utf8(out).map_err(|_| TokenError::new("malformed", "invalid percent encoding"))
}

struct UrlParts {
    scheme: String,
    netloc: String,
    path: String,
    query: String,
    fragment: String,
}

fn split_url(raw: &str) -> Result<UrlParts, TokenError> {
    let colon = raw.find(':').ok_or_else(|| TokenError::new("malformed", "URL has no scheme"))?;
    let scheme = raw[..colon].to_string();
    if scheme.is_empty()
        || !scheme.as_bytes()[0].is_ascii_alphabetic()
        || !scheme
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'.' | b'-'))
    {
        return Err(TokenError::new("malformed", "URL has an invalid scheme"));
    }
    let mut rest = &raw[colon + 1..];
    if let Some(after) = rest.strip_prefix("//") {
        rest = after;
    } else {
        return Ok(UrlParts {
            scheme,
            netloc: String::new(),
            path: rest.to_string(),
            query: String::new(),
            fragment: String::new(),
        });
    }
    let auth_end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
    let netloc = rest[..auth_end].to_string();
    let mut tail = &rest[auth_end..];
    let fragment = match tail.find('#') {
        Some(index) => {
            let fragment = tail[index + 1..].to_string();
            tail = &tail[..index];
            fragment
        }
        None => String::new(),
    };
    let query = match tail.find('?') {
        Some(index) => {
            let query = tail[index + 1..].to_string();
            tail = &tail[..index];
            query
        }
        None => String::new(),
    };
    Ok(UrlParts {
        scheme,
        netloc,
        path: tail.to_string(),
        query,
        fragment,
    })
}

fn hostname_of(netloc: &str) -> String {
    let host = match netloc.rfind('@') {
        Some(index) => &netloc[index + 1..],
        None => netloc,
    };
    if let Some(rest) = host.strip_prefix('[') {
        if let Some(end) = rest.find(']') {
            return rest[..end].to_lowercase();
        }
    }
    match host.rsplit_once(':') {
        Some((name, port)) if !port.is_empty() && port.bytes().all(|b| b.is_ascii_digit()) => {
            name.to_lowercase()
        }
        _ => host.to_lowercase(),
    }
}

fn parse_query(query: &str) -> Result<Vec<(String, String)>, TokenError> {
    let mut out = Vec::new();
    if query.is_empty() {
        return Ok(out);
    }
    for part in query.split('&') {
        if part.is_empty() {
            continue;
        }
        let (raw_key, raw_value) = match part.split_once('=') {
            Some((key, value)) => (key, value),
            None => (part, ""),
        };
        let key = percent_decode(raw_key, true)?;
        let value = percent_decode(raw_value, true)?;
        out.push((key, value));
    }
    Ok(out)
}

fn single_params(query: &str, allowed: &[&str]) -> Result<Vec<(String, String)>, TokenError> {
    let pairs = parse_query(query)?;
    let mut out: Vec<(String, String)> = Vec::new();
    for (key, value) in pairs {
        if !allowed.contains(&key.as_str()) {
            return Err(TokenError::new(
                "invalid_field",
                format!("Unexpected link parameter '{}'", key),
            ));
        }
        if out.iter().any(|(existing, _)| existing == &key) {
            return Err(TokenError::new(
                "invalid_field",
                format!("Duplicate link parameter '{}'", key),
            ));
        }
        out.push((key, value));
    }
    Ok(out)
}

fn param<'a>(pairs: &'a [(String, String)], key: &str) -> Option<&'a str> {
    pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
}

fn check_token_syntax(token: &str) -> Result<String, TokenError> {
    if !token.starts_with(&format!("{}.", TOKEN_VERSION)) {
        return Err(TokenError::new("malformed", "Token is not in the fq1.<payload>.<signature> form"));
    }
    let parts: Vec<&str> = token.split('.').collect();
    let valid_part = |part: &str| {
        !part.is_empty()
            && part
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
    };
    if parts.len() != 3 || !valid_part(parts[1]) || !valid_part(parts[2]) {
        return Err(TokenError::new("malformed", "Token is not in the fq1.<payload>.<signature> form"));
    }
    Ok(token.to_string())
}

fn parse_rev_param(value: Option<&str>) -> Result<Option<i64>, TokenError> {
    match value {
        None | Some("") => Ok(None),
        Some(text) => {
            let rev: i64 = text
                .parse()
                .map_err(|_| TokenError::new("invalid_field", "Revision must be an integer"))?;
            validate_rev(Some(rev))
        }
    }
}

fn parse_mode_param(value: Option<&str>) -> Result<Option<String>, TokenError> {
    match value {
        None | Some("") => Ok(None),
        Some(text) => Ok(Some(validate_mode(Some(text))?)),
    }
}

fn parse_protocol(raw: &str) -> Result<OpenLink, TokenError> {
    let mut rest = &raw[SCHEME.len() + 1..];
    if let Some(stripped) = rest.strip_prefix("//") {
        rest = stripped;
    }
    let (head_part, tail) = match rest.split_once('/') {
        Some((head, tail)) => (head, tail),
        None => (rest, ""),
    };
    let (head, mut query) = match head_part.split_once('?') {
        Some((head, query)) => (head, query.to_string()),
        None => (head_part, String::new()),
    };
    let tail = match tail.split_once('?') {
        Some((tail, extra)) => {
            if !query.is_empty() {
                query.push('&');
            }
            query.push_str(extra);
            tail
        }
        None => tail,
    };
    let action = head.to_lowercase();
    if action.is_empty() {
        return Err(TokenError::new("malformed", "Formularly link has no action"));
    }
    if action == "open" {
        let params = single_params(&query, &["token", "id", "doc", "rev", "mode"])?;
        if let Some(raw_token) = param(&params, "token") {
            if ["id", "doc", "rev", "mode"].iter().any(|k| param(&params, k).is_some()) {
                return Err(TokenError::new(
                    "invalid_field",
                    "A token link must not carry id/doc/rev/mode",
                ));
            }
            let token = check_token_syntax(&percent_decode(raw_token, false)?)?;
            return Ok(OpenLink {
                kind: "protocol".into(),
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
            .ok_or_else(|| TokenError::new("malformed", "Formularly link needs a token or an id"))?;
        let equation_id = validate_equation_id(&percent_decode(raw_id, false)?)?;
        let document = match param(&params, "doc") {
            Some(value) => Some(validate_document(Some(&percent_decode(value, false)?))?.unwrap()),
            None => None,
        };
        let rev = parse_rev_param(param(&params, "rev"))?;
        let mode = parse_mode_param(param(&params, "mode"))?;
        return Ok(OpenLink {
            kind: "id".into(),
            action: "open".into(),
            url: raw.to_string(),
            token: None,
            equation_id: Some(equation_id),
            document,
            rev,
            mode,
            web_base: None,
        });
    }
    if action == "equation" {
        let segments: Vec<&str> = tail.split('/').filter(|s| !s.is_empty()).collect();
        if segments.len() != 1 {
            return Err(TokenError::new("malformed", "Equation link must name exactly one equation"));
        }
        let equation_id = validate_equation_id(&percent_decode(segments[0], false)?)?;
        let params = single_params(&query, &["doc", "rev", "mode"])?;
        let document = match param(&params, "doc") {
            Some(value) => Some(validate_document(Some(&percent_decode(value, false)?))?.unwrap()),
            None => None,
        };
        let rev = parse_rev_param(param(&params, "rev"))?;
        let mode = parse_mode_param(param(&params, "mode"))?;
        return Ok(OpenLink {
            kind: "id".into(),
            action: "equation".into(),
            url: raw.to_string(),
            token: None,
            equation_id: Some(equation_id),
            document,
            rev,
            mode,
            web_base: None,
        });
    }
    Err(TokenError::new(
        "invalid_field",
        format!("Unknown formularly action '{}'", action),
    ))
}

fn parse_web(raw: &str, local_web: bool) -> Result<OpenLink, TokenError> {
    let parts = split_url(raw)?;
    let scheme = parts.scheme.to_lowercase();
    if (scheme != "http" && scheme != "https") || parts.netloc.is_empty() {
        return Err(TokenError::new(
            "unsupported_scheme",
            "Web link must be an absolute http(s) URL",
        ));
    }
    if parts.netloc.contains('@') {
        return Err(TokenError::new("invalid_field", "Web link must not contain credentials"));
    }
    let host = hostname_of(&parts.netloc);
    if local_web && !is_loopback_host(Some(&host)) {
        return Err(TokenError::new(
            "invalid_field",
            "Deep link must point at the local Formularly service",
        ));
    }
    let mut token: Option<String> = None;
    if !parts.fragment.is_empty() {
        let frag = &parts.fragment;
        if let Some(value) = frag.strip_prefix("open=").or_else(|| frag.strip_prefix("token=")) {
            token = Some(percent_decode(value, false)?);
        } else if frag.contains("open=") || frag.contains("token=") {
            let pairs = parse_query(frag)?;
            if let Some((_, value)) = pairs
                .iter()
                .find(|(k, _)| k == "open")
                .or_else(|| pairs.iter().find(|(k, _)| k == "token"))
            {
                token = Some(value.clone());
            }
        }
    }
    if token.is_none() && !parts.query.is_empty() {
        let pairs = parse_query(&parts.query)?;
        for key in ["open", "token"] {
            let matches: Vec<&String> = pairs
                .iter()
                .filter(|(k, _)| k == key)
                .map(|(_, v)| v)
                .collect();
            if !matches.is_empty() {
                if matches.len() != 1 {
                    return Err(TokenError::new("invalid_field", "Duplicate open token in link"));
                }
                token = Some(matches[0].clone());
                break;
            }
        }
    }
    let token = token.ok_or_else(|| TokenError::new("malformed", "Web link does not contain an open token"))?;
    let compact = check_token_syntax(&token)?;
    let base = format!("{}://{}{}", parts.scheme, parts.netloc, parts.path)
        .trim_end_matches('/')
        .to_string();
    Ok(OpenLink {
        kind: "web".into(),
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
pub fn parse_link(url: &str, local_web: bool) -> Result<OpenLink, TokenError> {
    let raw = url.trim();
    if raw.is_empty() {
        return Err(TokenError::new("malformed", "Link is empty"));
    }
    if raw.len() > MAX_URL_LENGTH {
        return Err(TokenError::new("too_long", "Link is too long"));
    }
    if raw.chars().any(|ch| (ch as u32) < 32 || ch == '\u{7f}') {
        return Err(TokenError::new("malformed", "Link contains control characters"));
    }
    let lower = raw.to_lowercase();
    if lower.starts_with(&format!("{}:", SCHEME)) {
        return parse_protocol(raw);
    }
    if lower.starts_with("http://") || lower.starts_with("https://") {
        return parse_web(raw, local_web);
    }
    Err(TokenError::new(
        "unsupported_scheme",
        "Only formularly:// and http(s) links are accepted",
    ))
}

/// Accept a bare compact token or a link; return `(token, link)`.
pub fn parse_token_or_link(value: &str, local_web: bool) -> Result<(Option<String>, Option<OpenLink>), TokenError> {
    let raw = value.trim();
    if raw.is_empty() {
        return Err(TokenError::new("malformed", "Empty token or link"));
    }
    if raw.starts_with(&format!("{}.", TOKEN_VERSION)) {
        return Ok((Some(check_token_syntax(raw)?), None));
    }
    let link = parse_link(raw, local_web)?;
    Ok((link.token.clone(), Some(link)))
}

pub fn build_protocol_url(token: &str, action: &str) -> Result<String, TokenError> {
    if action != "open" {
        return Err(TokenError::new("invalid_field", "Only the 'open' protocol action is supported"));
    }
    let compact = check_token_syntax(token)?;
    Ok(format!("{}://{}?token={}", SCHEME, action, percent_encode(&compact)))
}

pub fn build_web_url(token: &str, base: &str) -> Result<String, TokenError> {
    let compact = check_token_syntax(token)?;
    let root = normalize_base(base)?;
    Ok(format!("{}/#open={}", root, percent_encode(&compact)))
}

pub fn build_id_link(
    equation_id: &str,
    document: Option<&str>,
    rev: Option<i64>,
    mode: Option<&str>,
) -> Result<String, TokenError> {
    let eq_id = validate_equation_id(equation_id)?;
    let doc = validate_document(document)?;
    let rev_v = validate_rev(rev)?;
    let mode_v = match mode {
        Some(value) => Some(validate_mode(Some(value))?),
        None => None,
    };
    let mut query: Vec<String> = Vec::new();
    if let Some(doc) = doc {
        query.push(format!("doc={}", percent_encode(&doc)));
    }
    if let Some(rev) = rev_v {
        query.push(format!("rev={}", rev));
    }
    if let Some(mode) = mode_v {
        query.push(format!("mode={}", percent_encode(&mode)));
    }
    let suffix = if query.is_empty() { String::new() } else { format!("?{}", query.join("&")) };
    Ok(format!("{}://equation/{}{}", SCHEME, percent_encode(&eq_id), suffix))
}

pub fn normalize_base(base: &str) -> Result<String, TokenError> {
    let raw = base.trim();
    if raw.is_empty() {
        return Err(TokenError::new("invalid_field", "Base URL is empty"));
    }
    let parts = split_url(raw)?;
    if (parts.scheme != "http" && parts.scheme != "https") || parts.netloc.is_empty() {
        return Err(TokenError::new("invalid_field", "Base URL must be an absolute http(s) URL"));
    }
    if parts.netloc.contains('@') {
        return Err(TokenError::new("invalid_field", "Base URL must not contain credentials"));
    }
    if !parts.query.is_empty() || !parts.fragment.is_empty() {
        return Err(TokenError::new("invalid_field", "Base URL must not contain a query or fragment"));
    }
    Ok(raw.trim_end_matches('/').to_string())
}

pub fn is_loopback_host(host: Option<&str>) -> bool {
    let Some(host) = host else { return false };
    let h = host.trim_matches(|c| c == '[' || c == ']').to_lowercase();
    if h.is_empty() {
        return false;
    }
    matches!(h.as_str(), "localhost" | "127.0.0.1" | "::1" | "0:0:0:0:0:0:0:1")
        || h.ends_with(".localhost")
}

pub fn alt_text(equation_id: &str) -> Result<String, TokenError> {
    Ok(format!("{}{}", ALT_TEXT_PREFIX, validate_equation_id(equation_id)?))
}

pub fn marker(equation_id: &str) -> Result<String, TokenError> {
    Ok(format!("{}{}", MARKER_PREFIX, validate_equation_id(equation_id)?))
}

fn push_unique(out: &mut Vec<String>, value: String) {
    if !out.contains(&value) {
        out.push(value);
    }
}

/// Extract equation ids from `formularly:eq:<id>` and `formularly://equation/<id>` markers.
pub fn extract_equation_ids(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let bytes = text.as_bytes();
    let mut pos = 0;
    while let Some(found) = text[pos..].find("formularly:") {
        let start = pos + found + "formularly:".len();
        let mut cursor = start;
        if text[cursor..].starts_with("//") {
            cursor += 2;
        }
        let id_start = if text[cursor..].starts_with("eq:") {
            cursor + 3
        } else if text[cursor..].starts_with("equation/") {
            cursor + "equation/".len()
        } else {
            pos = start;
            continue;
        };
        let mut end = id_start;
        while end < bytes.len() {
            let ch = bytes[end] as char;
            if ch.is_ascii_alphanumeric() || matches!(ch, '_' | '.' | ':' | '-') {
                end += 1;
            } else {
                break;
            }
        }
        if end > id_start {
            let candidate = &text[id_start..end];
            if validate_equation_id(candidate).is_ok() {
                push_unique(&mut out, candidate.to_string());
            }
        }
        pos = end.max(start);
        if pos >= text.len() {
            break;
        }
    }
    out
}

/// Return Formularly protocol links and web deep links found in `text`.
pub fn extract_links(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut pos = 0;
    while let Some(found) = text[pos..].find("formularly:") {
        let start = pos + found;
        let mut end = start;
        while end < text.len() {
            let ch = text[end..].chars().next().unwrap();
            if ch.is_whitespace() || matches!(ch, '"' | '\'' | '<' | '>') {
                break;
            }
            end += ch.len_utf8();
        }
        let link = text[start..end].trim_end_matches(|c| matches!(c, '.' | ',' | ';' | ':' | ')' | ']' | '}'));
        if !link.is_empty() {
            push_unique(&mut out, link.to_string());
        }
        pos = end.max(start + 1);
        if pos >= text.len() {
            break;
        }
    }
    // Web deep links: http(s) URLs whose query or fragment carries an fq1 token.
    let mut index = 0;
    let lower = text.to_lowercase();
    while index < lower.len() {
        let next = ["http://", "https://"]
            .iter()
            .filter_map(|prefix| lower[index..].find(prefix).map(|i| index + i))
            .min();
        let Some(start) = next else { break };
        let mut end = start;
        while end < text.len() {
            let ch = text[end..].chars().next().unwrap();
            if ch.is_whitespace() || matches!(ch, '"' | '\'' | '<' | '>') {
                break;
            }
            end += ch.len_utf8();
        }
        let link = text[start..end].trim_end_matches(|c| matches!(c, '.' | ',' | ';' | ':' | ')' | ']' | '}'));
        if (link.contains("#open=fq1.") || link.contains("#token=fq1.") || link.contains("?open=fq1.") || link.contains("?token=fq1.")
            || link.contains("&open=fq1.") || link.contains("&token=fq1."))
            && !link.contains(' ')
        {
            push_unique(&mut out, link.to_string());
        }
        index = end.max(start + 1);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::eqopen::tokens::{generate_key, TokenCodec};

    fn token() -> String {
        let codec = TokenCodec::new(generate_key(), &[]);
        codec
            .mint_open("eq_ABC123DEF456", None, None, None, None, None, Some(900), Some(1_700_000_000), Some("nonce12345678"))
            .unwrap()
            .0
    }

    #[test]
    fn protocol_url_round_trip() {
        let tok = token();
        let url = build_protocol_url(&tok, "open").unwrap();
        assert!(url.starts_with("formularly://open?token=fq1."));
        let link = parse_link(&url, false).unwrap();
        assert_eq!(link.kind, "protocol");
        assert_eq!(link.action, "open");
        assert_eq!(link.token.as_deref(), Some(tok.as_str()));
        assert!(link.equation_id.is_none());
        let link = parse_link(&format!("formularly:open?token={}", tok), false).unwrap();
        assert_eq!(link.kind, "protocol");
        assert_eq!(link.token.as_deref(), Some(tok.as_str()));
    }

    #[test]
    fn web_url_round_trip_in_fragment_and_query() {
        let tok = token();
        for base in ["http://127.0.0.1:8000", "https://localhost:8443/", "http://localhost:8000/app"] {
            let url = build_web_url(&tok, base).unwrap();
            assert!(url.contains(&format!("#open={}", tok)));
            let link = parse_link(&url, true).unwrap();
            assert_eq!(link.kind, "web");
            assert_eq!(link.token.as_deref(), Some(tok.as_str()));
            assert_eq!(link.web_base.as_deref(), Some(normalize_base(base).unwrap().as_str()));
        }
        let query_url = format!("http://127.0.0.1:8000/?open={}", tok);
        assert_eq!(parse_link(&query_url, true).unwrap().token.as_deref(), Some(tok.as_str()));
        let token_hash = format!("http://127.0.0.1:8000/#token={}", tok);
        assert_eq!(parse_link(&token_hash, true).unwrap().token.as_deref(), Some(tok.as_str()));
    }

    #[test]
    fn id_link_round_trip_with_document_and_mode() {
        let url = build_id_link("eq_ABC123DEF456", Some(r"C:\Docs\a b.docx"), Some(4), Some("window")).unwrap();
        assert!(url.starts_with("formularly://equation/eq_ABC123DEF456?"));
        let link = parse_link(&url, false).unwrap();
        assert_eq!(link.kind, "id");
        assert_eq!(link.action, "equation");
        assert_eq!(link.equation_id.as_deref(), Some("eq_ABC123DEF456"));
        assert_eq!(link.document.as_deref(), Some(r"C:\Docs\a b.docx"));
        assert_eq!(link.rev, Some(4));
        assert_eq!(link.mode.as_deref(), Some("window"));
        assert!(link.token.is_none());
        let link = parse_link("formularly://open?id=eq_ABC123DEF456&rev=2&mode=panel", false).unwrap();
        assert_eq!(link.kind, "id");
        assert_eq!(link.equation_id.as_deref(), Some("eq_ABC123DEF456"));
        assert_eq!(link.rev, Some(2));
        assert_eq!(link.mode.as_deref(), Some("panel"));
    }

    #[test]
    fn parse_token_or_link_and_markers() {
        let tok = token();
        let (parsed, link) = parse_token_or_link(&tok, false).unwrap();
        assert_eq!(parsed.as_deref(), Some(tok.as_str()));
        assert!(link.is_none());
        let (parsed, link) = parse_token_or_link(&build_protocol_url(&tok, "open").unwrap(), false).unwrap();
        assert_eq!(parsed.as_deref(), Some(tok.as_str()));
        assert_eq!(link.unwrap().kind, "protocol");
        let (parsed, link) = parse_token_or_link(&build_id_link("eq_ABC123DEF456", None, None, None).unwrap(), false).unwrap();
        assert!(parsed.is_none());
        assert_eq!(link.unwrap().kind, "id");
        assert_eq!(marker("eq_ABC123DEF456").unwrap(), "formularly:eq:eq_ABC123DEF456");
        assert_eq!(alt_text("eq_ABC123DEF456").unwrap(), "Formularly equation eq_ABC123DEF456");
        let text = format!(
            "see {} and {} and {}",
            marker("eq_ABC123DEF456").unwrap(),
            build_id_link("eq_XYZ123456789", None, None, None).unwrap(),
            marker("eq_ABC123DEF456").unwrap()
        );
        assert_eq!(extract_equation_ids(&text), vec!["eq_ABC123DEF456", "eq_XYZ123456789"]);
        assert!(extract_equation_ids("nothing here").is_empty());
    }

    #[test]
    fn extract_links_finds_protocol_and_web_links() {
        let tok = token();
        let proto = build_protocol_url(&tok, "open").unwrap();
        let web = build_web_url(&tok, "https://localhost:8443").unwrap();
        let text = format!("({}). Also {}, and a plain https://example.com link.", proto, web);
        let found = extract_links(&text);
        assert!(found.contains(&proto));
        assert!(found.contains(&web));
        assert!(!found.iter().any(|l| l == "https://example.com"));
    }

    #[test]
    fn loopback_and_base_normalisation() {
        for host in ["localhost", "127.0.0.1", "::1", "[::1]", "app.localhost"] {
            assert!(is_loopback_host(Some(host)), "{host}");
        }
        for host in ["example.com", "192.168.1.2", ""] {
            assert!(!is_loopback_host(Some(host)), "{host}");
        }
        assert!(!is_loopback_host(None));
        assert_eq!(normalize_base("https://localhost:8443/").unwrap(), "https://localhost:8443");
        assert!(normalize_base("ftp://localhost").is_err());
        assert!(normalize_base("https://localhost/?x=1").is_err());
    }

    #[test]
    fn rejections() {
        let tok = token();
        let bad = [
            "".to_string(),
            "   ".into(),
            "javascript:alert(1)".into(),
            "file:///etc/passwd".into(),
            "data:text/html,<script>alert(1)</script>".into(),
            "formularly://delete?id=eq_ABC123DEF456".into(),
            format!("formularly://open?token={}&extra=1", tok),
            "formularly://open?token=fq1.a".into(),
            format!("formularly://open?token={}&id=eq_ABC123DEF456", tok),
            "formularly://equation/".into(),
            "formularly://equation/a/b".into(),
            "formularly://equation/..%2Fetc".into(),
            "formularly://equation/eq_ABC123DEF456?rev=abc".into(),
            "formularly://equation/eq_ABC123DEF456?mode=fullscreen".into(),
            format!("formularly://open?token={}&token={}", tok, tok),
            format!("formularly://open?token={}&doc=a%0Ab", tok),
            format!("http://evil.example/#open={}", tok),
            format!("https://user:pass@localhost:8000/#open={}", tok),
            "http://127.0.0.1:8000/".into(),
            "http://127.0.0.1:8000/#open=notatoken".into(),
            format!("https://example.com/{}", "a".repeat(5000)),
        ];
        for url in &bad {
            assert!(parse_link(url, true).is_err(), "{url:?}");
        }
        assert_eq!(
            parse_link(&format!("https://formularly.example/app/#open={}", tok), false)
                .unwrap()
                .kind,
            "web"
        );
        let err = parse_link(&format!("formularly://open?token={}\u{0}", tok), false).unwrap_err();
        assert_eq!(err.code, "malformed");
        let long_doc = format!("formularly://open?token={}&doc={}", tok, percent_encode(&"x".repeat(5000)));
        assert_eq!(parse_link(&long_doc, false).unwrap_err().code, "too_long");
    }
}
