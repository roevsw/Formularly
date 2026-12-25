//! Own-page check for the local HTTP API.
//!
//! Every `/api/` route that changes state or reveals data must be reached from
//! Formularly's own page (or by an explicit local client such as the command
//! line, the desktop shell, the native window host or a test):
//!
//! * the `Host` header names a loopback address with our own port;
//! * when the browser sends `Origin`, it is our exact same origin;
//! * when it sends `Referer`, its origin is ours;
//! * when it sends `Sec-Fetch-Site`, it is `same-origin` or `none` (a typed
//!   address);
//! * a request without `Origin`, `Referer` and `Sec-Fetch-Site` is a
//!   non-browser local client and must identify itself with the explicit
//!   `X-Formularly-Client: local` header (or the instance bearer token).
//!
//! A browser never sends a cross-origin request with the right `Host` and no
//! `Origin`/`Referer`/`Sec-Fetch-Site`: same-origin `POST` carries `Origin`,
//! same-origin `GET` carries `Referer` and `Sec-Fetch-Site: same-origin`, and
//! a typed address carries `Sec-Fetch-Site: none`. Requiring the explicit
//! local-client header for headerless requests therefore closes the
//! missing-Origin hole while keeping the application's own page, the native
//! window, the desktop shell, the command line and the tests working.

/// Header a non-browser local client sends when it has no browser origin
/// headers of its own (command line, desktop shell, native window host,
/// tests, MCP clients).
pub const CLIENT_HEADER: &str = "x-formularly-client";
/// The one accepted value of [`CLIENT_HEADER`] (case-insensitive).
pub const CLIENT_VALUE: &str = "local";

/// Why an `/api/` request was refused.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OwnPageError {
    /// The `Host` header is missing, not a loopback address or has another port.
    HostNotAllowed,
    /// A foreign `Origin`, `Referer` or `Sec-Fetch-Site`.
    OriginNotAllowed,
    /// No `Origin`, `Referer` or `Sec-Fetch-Site` and no explicit local-client
    /// marker.
    MissingOrigin,
}

impl OwnPageError {
    pub fn code(self) -> &'static str {
        match self {
            OwnPageError::HostNotAllowed => "host_not_allowed",
            OwnPageError::OriginNotAllowed | OwnPageError::MissingOrigin => "forbidden_origin",
        }
    }

    pub fn message(self) -> &'static str {
        match self {
            OwnPageError::HostNotAllowed => {
                "Requests must use Formularly's loopback Host address and port"
            }
            OwnPageError::OriginNotAllowed => {
                "Cross-origin requests are not allowed; use Formularly's own page"
            }
            OwnPageError::MissingOrigin => {
                "Missing Origin: requests without same-origin browser headers must identify as a local client"
            }
        }
    }

    pub fn status(self) -> u16 {
        403
    }
}

/// Parse a `Host` header into `(lowercase loopback host, port)`.
///
/// The port must be present: the loopback listener is bound to one exact port
/// and a `Host` header for another port is not our own page.
pub fn parse_loopback_host(value: &str) -> Option<(String, u16)> {
    let value = value.trim();
    if value.is_empty() {
        return None;
    }
    let (host, port_text) = if let Some(rest) = value.strip_prefix('[') {
        let end = rest.find(']')?;
        if end == 0 {
            return None;
        }
        let host = rest[..end].to_ascii_lowercase();
        let tail = &rest[end + 1..];
        let port_text = tail.strip_prefix(':')?;
        (host, port_text)
    } else {
        if value.matches(':').count() != 1 {
            return None;
        }
        let (host, port_text) = value.split_once(':')?;
        (host.to_ascii_lowercase(), port_text)
    };
    if !matches!(host.as_str(), "127.0.0.1" | "localhost" | "::1") {
        return None;
    }
    if port_text.is_empty() || !port_text.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    let port: u16 = port_text.parse().ok()?;
    Some((host, port))
}

/// The exact origins of Formularly's own page on our port.
pub fn allowed_origins(scheme: &str, port: u16) -> Vec<String> {
    vec![
        format!("{scheme}://127.0.0.1:{port}"),
        format!("{scheme}://localhost:{port}"),
        format!("{scheme}://[::1]:{port}"),
    ]
}

fn normalize_origin(value: &str) -> String {
    value.trim().trim_end_matches('/').to_ascii_lowercase()
}

fn origin_allowed(origin: &str, scheme: &str, port: u16) -> bool {
    let origin = normalize_origin(origin);
    if origin.is_empty() {
        return false;
    }
    allowed_origins(scheme, port).iter().any(|allowed| allowed == &origin)
}

fn referer_origin_allowed(referer: &str, scheme: &str, port: u16) -> bool {
    let value = referer.trim();
    let Some((ref_scheme, rest)) = value.split_once("://") else {
        return false;
    };
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let origin = format!("{}://{}", ref_scheme.to_ascii_lowercase(), authority.to_ascii_lowercase());
    origin_allowed(&origin, scheme, port)
}

/// True when a header value marks an explicit non-browser local client.
pub fn is_local_client_header(value: &str) -> bool {
    value.trim().eq_ignore_ascii_case(CLIENT_VALUE)
}

/// Apply the own-page check to one `/api/` request.
///
/// `get` is a case-insensitive header lookup (lowercase header name in,
/// value out). `bearer_token_ok` is true when the request carries the
/// instance's own bearer token (a capability no foreign page can set without
/// a CORS preflight that the server does not grant).
pub fn check_request<F>(
    method: &str,
    scheme: &str,
    port: u16,
    host_header: Option<&str>,
    get: F,
    bearer_token_ok: bool,
) -> Result<(), OwnPageError>
where
    F: Fn(&str) -> Option<String>,
{
    let host_ok = host_header
        .and_then(parse_loopback_host)
        .map(|(_host, header_port)| header_port == port)
        .unwrap_or(false);
    if !host_ok {
        return Err(OwnPageError::HostNotAllowed);
    }
    let site = get("sec-fetch-site").unwrap_or_default().trim().to_ascii_lowercase();
    let site_ok = site.is_empty() || site == "same-origin" || site == "none";
    if !site_ok {
        return Err(OwnPageError::OriginNotAllowed);
    }
    let origin_value = get("origin").unwrap_or_default();
    let origin = origin_value.trim();
    if !origin.is_empty() && !origin_allowed(origin, scheme, port) {
        return Err(OwnPageError::OriginNotAllowed);
    }
    let referer_value = get("referer").unwrap_or_default();
    let referer = referer_value.trim();
    if !referer.is_empty() && !referer_origin_allowed(referer, scheme, port) {
        return Err(OwnPageError::OriginNotAllowed);
    }
    if get(CLIENT_HEADER)
        .map(|value| is_local_client_header(&value))
        .unwrap_or(false)
        || bearer_token_ok
    {
        return Ok(());
    }
    if !origin.is_empty() || !referer.is_empty() || site == "same-origin" || site == "none" {
        return Ok(());
    }
    // Same-origin GET requests carry no Origin; browsers send a same-origin
    // Referer or Sec-Fetch-Site. Headerless requests are non-browser local
    // clients and needed the explicit local-client marker above.
    let _ = method;
    Err(OwnPageError::MissingOrigin)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn check(method: &str, headers: &[(&str, &str)], bearer: bool) -> Result<(), OwnPageError> {
        let map: HashMap<String, String> = headers
            .iter()
            .map(|(k, v)| (k.to_ascii_lowercase(), v.to_string()))
            .collect();
        let host = map.get("host").map(String::as_str);
        check_request(method, "http", 8765, host, |name| map.get(name).cloned(), bearer)
    }

    #[test]
    fn loopback_host_with_port_is_required() {
        assert!(parse_loopback_host("127.0.0.1:8765").is_some());
        assert!(parse_loopback_host("localhost:8765").is_some());
        assert!(parse_loopback_host("[::1]:8765").is_some());
        assert!(parse_loopback_host("evil.example:8765").is_none());
        assert!(parse_loopback_host("127.0.0.1").is_none());
        assert_eq!(check("GET", &[("Host", "127.0.0.1:1")], false), Err(OwnPageError::HostNotAllowed));
        assert_eq!(check("GET", &[("Host", "evil.example")], false), Err(OwnPageError::HostNotAllowed));
    }

    #[test]
    fn browser_same_origin_requests_pass() {
        let origin = "http://127.0.0.1:8765";
        assert_eq!(check("POST", &[("Host", "127.0.0.1:8765"), ("Origin", origin)], false), Ok(()));
        assert_eq!(
            check(
                "GET",
                &[("Host", "127.0.0.1:8765"), ("Referer", "http://localhost:8765/index.html"), ("Sec-Fetch-Site", "same-origin")],
                false
            ),
            Ok(())
        );
        assert_eq!(check("GET", &[("Host", "127.0.0.1:8765"), ("Sec-Fetch-Site", "none")], false), Ok(()));
    }

    #[test]
    fn foreign_origin_and_host_are_refused() {
        assert_eq!(
            check("POST", &[("Host", "127.0.0.1:8765"), ("Origin", "https://evil.example")], false),
            Err(OwnPageError::OriginNotAllowed)
        );
        assert_eq!(
            check("GET", &[("Host", "127.0.0.1:8765"), ("Referer", "https://evil.example/page")], false),
            Err(OwnPageError::OriginNotAllowed)
        );
        assert_eq!(
            check("GET", &[("Host", "127.0.0.1:8765"), ("Sec-Fetch-Site", "cross-site")], false),
            Err(OwnPageError::OriginNotAllowed)
        );
        assert_eq!(
            check("POST", &[("Host", "evil.example"), ("Origin", "http://127.0.0.1:8765")], false),
            Err(OwnPageError::HostNotAllowed)
        );
    }

    #[test]
    fn missing_origin_needs_local_client_marker_or_token() {
        assert_eq!(
            check("POST", &[("Host", "127.0.0.1:8765")], false),
            Err(OwnPageError::MissingOrigin)
        );
        assert_eq!(
            check(
                "POST",
                &[("Host", "127.0.0.1:8765"), ("X-Formularly-Client", "local")],
                false
            ),
            Ok(())
        );
        assert_eq!(check("POST", &[("Host", "127.0.0.1:8765")], true), Ok(()));
        // A foreign browser signal refuses even with the local-client header.
        assert_eq!(
            check(
                "POST",
                &[("Host", "127.0.0.1:8765"), ("X-Formularly-Client", "local"), ("Origin", "https://evil.example")],
                false
            ),
            Err(OwnPageError::OriginNotAllowed)
        );
    }
}
