//! A small HTTP/1.1 client for the local Formularly service.
//!
//! The desktop shell only talks to the loopback service it starts itself:
//! `GET /api/health`, `POST /api/open/request` and a few diagnostics. Keeping
//! the client here avoids pulling a full HTTP stack into the desktop binary;
//! HTTPS responses use rustls with the same trust model as the launcher (the
//! local development certificate is self-signed, so the certificate chain is
//! not verified, matching the browser flow where the user accepts the local
//! certificate once).

use serde_json::Value;
use std::fmt;
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
#[cfg(feature = "tls")]
use std::sync::{Arc, OnceLock};
use std::time::Duration;

pub const MAX_RESPONSE_BYTES: usize = 8 * 1024 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HttpErrorKind {
    InvalidUrl,
    Io,
    Protocol,
    Tls,
    Json,
    TooLarge,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HttpError {
    pub kind: HttpErrorKind,
    pub message: String,
}

impl HttpError {
    pub fn new(kind: HttpErrorKind, message: impl Into<String>) -> Self {
        HttpError { kind, message: message.into() }
    }
}

impl fmt::Display for HttpError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for HttpError {}

fn io_error(action: &str, error: io::Error) -> HttpError {
    HttpError::new(HttpErrorKind::Io, format!("{action}: {error}"))
}

fn protocol_error(message: impl Into<String>) -> HttpError {
    HttpError::new(HttpErrorKind::Protocol, message)
}

/// Scheme, host and port of a local service address.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BaseUrl {
    pub scheme: String,
    pub host: String,
    pub port: u16,
}

fn split_host_port(authority: &str, scheme: &str) -> Result<(String, u16), HttpError> {
    let default_port = if scheme == "https" { 443 } else { 80 };
    if let Some(rest) = authority.strip_prefix('[') {
        let end = rest
            .find(']')
            .ok_or_else(|| HttpError::new(HttpErrorKind::InvalidUrl, "Address has an unclosed IPv6 literal"))?;
        let host = rest[..end].to_string();
        let tail = &rest[end + 1..];
        if tail.is_empty() {
            return Ok((host, default_port));
        }
        let port_text = tail
            .strip_prefix(':')
            .ok_or_else(|| HttpError::new(HttpErrorKind::InvalidUrl, "Address has an invalid port"))?;
        let port = parse_port(port_text)?;
        return Ok((host, port));
    }
    match authority.rsplit_once(':') {
        Some((host, port_text)) if !host.contains(':') => {
            if host.is_empty() {
                return Err(HttpError::new(HttpErrorKind::InvalidUrl, "Address has no host"));
            }
            Ok((host.to_string(), parse_port(port_text)?))
        }
        _ => {
            if authority.is_empty() {
                return Err(HttpError::new(HttpErrorKind::InvalidUrl, "Address has no host"));
            }
            if authority.contains(':') && !authority.starts_with('[') && authority.matches(':').count() > 1 {
                return Err(HttpError::new(
                    HttpErrorKind::InvalidUrl,
                    "IPv6 addresses must be written in brackets",
                ));
            }
            Ok((authority.to_string(), default_port))
        }
    }
}

fn parse_port(text: &str) -> Result<u16, HttpError> {
    if text.is_empty() || !text.bytes().all(|b| b.is_ascii_digit()) {
        return Err(HttpError::new(HttpErrorKind::InvalidUrl, "Address has an invalid port"));
    }
    let port: u32 = text
        .parse()
        .map_err(|_| HttpError::new(HttpErrorKind::InvalidUrl, "Address has an invalid port"))?;
    if port == 0 || port > 65535 {
        return Err(HttpError::new(HttpErrorKind::InvalidUrl, "Address has an invalid port"));
    }
    Ok(port as u16)
}

impl BaseUrl {
    pub fn parse(input: &str) -> Result<BaseUrl, HttpError> {
        let raw = input.trim();
        let (scheme, rest) = raw
            .split_once("://")
            .ok_or_else(|| HttpError::new(HttpErrorKind::InvalidUrl, "Address must be an absolute http(s) URL"))?;
        let scheme = scheme.to_ascii_lowercase();
        if scheme != "http" && scheme != "https" {
            return Err(HttpError::new(HttpErrorKind::InvalidUrl, "Address must be an absolute http(s) URL"));
        }
        let end = rest
            .char_indices()
            .find(|(_, c)| matches!(c, '/' | '?' | '#'))
            .map(|(i, _)| i)
            .unwrap_or(rest.len());
        let authority = &rest[..end];
        let after = &rest[end..];
        if authority.contains('@') {
            return Err(HttpError::new(HttpErrorKind::InvalidUrl, "Address must not contain credentials"));
        }
        if after.contains('?') || after.contains('#') {
            return Err(HttpError::new(HttpErrorKind::InvalidUrl, "Address must not contain a query or fragment"));
        }
        if !(after.is_empty() || after == "/") {
            return Err(HttpError::new(HttpErrorKind::InvalidUrl, "Address must not contain a path"));
        }
        let (host, port) = split_host_port(authority, &scheme)?;
        Ok(BaseUrl { scheme, host, port })
    }

    pub fn authority(&self) -> String {
        if self.host.contains(':') {
            format!("[{}]:{}", self.host, self.port)
        } else {
            format!("{}:{}", self.host, self.port)
        }
    }

    pub fn origin(&self) -> String {
        format!("{}://{}", self.scheme, self.authority())
    }

    pub fn socket_addrs(&self) -> Result<Vec<SocketAddr>, HttpError> {
        let addrs: Vec<SocketAddr> = (self.host.as_str(), self.port)
            .to_socket_addrs()
            .map_err(|e| io_error("Could not resolve the service address", e))?
            .collect();
        if addrs.is_empty() {
            return Err(HttpError::new(HttpErrorKind::Io, "The service address resolved to no usable address"));
        }
        Ok(addrs)
    }

    pub fn connect(&self, timeout: Duration) -> Result<Box<dyn HttpStream>, HttpError> {
        let addrs = self.socket_addrs()?;
        let mut last_error: Option<io::Error> = None;
        let mut stream: Option<TcpStream> = None;
        for addr in addrs {
            match TcpStream::connect_timeout(&addr, timeout) {
                Ok(tcp) => {
                    stream = Some(tcp);
                    break;
                }
                Err(e) => last_error = Some(e),
            }
        }
        let tcp = match stream {
            Some(tcp) => tcp,
            None => {
                let detail = last_error
                    .map(|e| e.to_string())
                    .unwrap_or_else(|| "connection failed".to_string());
                return Err(HttpError::new(HttpErrorKind::Io, format!("Could not connect to the service: {detail}")));
            }
        };
        let _ = tcp.set_read_timeout(Some(timeout));
        let _ = tcp.set_write_timeout(Some(timeout));
        let _ = tcp.set_nodelay(true);
        if self.scheme == "https" {
            #[cfg(feature = "tls")]
            {
                return tls_connect(tcp, &self.host);
            }
            #[cfg(not(feature = "tls"))]
            {
                let _ = tcp;
                return Err(HttpError::new(
                    HttpErrorKind::Tls,
                    "HTTPS support is not compiled into this build",
                ));
            }
        }
        Ok(Box::new(tcp))
    }
}

/// Read/write stream used by the HTTP client; implemented for `TcpStream` and
/// for TLS connections.
pub trait HttpStream: Read + Write {}
impl<T: Read + Write> HttpStream for T {}

#[cfg(feature = "tls")]
#[derive(Debug)]
struct SelfSignedVerifier;

#[cfg(feature = "tls")]
impl rustls::client::danger::ServerCertVerifier for SelfSignedVerifier {
    fn verify_server_cert(
        &self,
        _end_entity: &rustls::pki_types::CertificateDer<'_>,
        _intermediates: &[rustls::pki_types::CertificateDer<'_>],
        _server_name: &rustls::pki_types::ServerName<'_>,
        _ocsp_response: &[u8],
        _now: rustls::pki_types::UnixTime,
    ) -> Result<rustls::client::danger::ServerCertVerified, rustls::Error> {
        Ok(rustls::client::danger::ServerCertVerified::assertion())
    }

    fn verify_tls12_signature(
        &self,
        _message: &[u8],
        _cert: &rustls::pki_types::CertificateDer<'_>,
        _dss: &rustls::DigitallySignedStruct,
    ) -> Result<rustls::client::danger::HandshakeSignatureValid, rustls::Error> {
        Ok(rustls::client::danger::HandshakeSignatureValid::assertion())
    }

    fn verify_tls13_signature(
        &self,
        _message: &[u8],
        _cert: &rustls::pki_types::CertificateDer<'_>,
        _dss: &rustls::DigitallySignedStruct,
    ) -> Result<rustls::client::danger::HandshakeSignatureValid, rustls::Error> {
        Ok(rustls::client::danger::HandshakeSignatureValid::assertion())
    }

    fn supported_verify_schemes(&self) -> Vec<rustls::SignatureScheme> {
        vec![
            rustls::SignatureScheme::RSA_PKCS1_SHA256,
            rustls::SignatureScheme::RSA_PKCS1_SHA384,
            rustls::SignatureScheme::RSA_PKCS1_SHA512,
            rustls::SignatureScheme::ECDSA_NISTP256_SHA256,
            rustls::SignatureScheme::ECDSA_NISTP384_SHA384,
            rustls::SignatureScheme::ECDSA_NISTP521_SHA512,
            rustls::SignatureScheme::RSA_PSS_SHA256,
            rustls::SignatureScheme::RSA_PSS_SHA384,
            rustls::SignatureScheme::RSA_PSS_SHA512,
            rustls::SignatureScheme::ED25519,
        ]
    }
}

#[cfg(feature = "tls")]
#[allow(deprecated)] // ring is the provider compiled into the workspace; the local certificate is self-signed
fn tls_config() -> Result<Arc<rustls::ClientConfig>, HttpError> {
    static CONFIG: OnceLock<Arc<rustls::ClientConfig>> = OnceLock::new();
    if let Some(config) = CONFIG.get() {
        return Ok(config.clone());
    }
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let config = rustls::ClientConfig::builder_with_provider(provider)
        .with_safe_default_protocol_versions()
        .map_err(|e| HttpError::new(HttpErrorKind::Tls, format!("TLS configuration failed: {e}")))?
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(SelfSignedVerifier))
        .with_no_client_auth();
    let config = Arc::new(config);
    let _ = CONFIG.set(config.clone());
    Ok(config)
}

#[cfg(feature = "tls")]
fn tls_connect(tcp: TcpStream, host: &str) -> Result<Box<dyn HttpStream>, HttpError> {
    let config = tls_config()?;
    let server_name = rustls::pki_types::ServerName::try_from(host.to_string())
        .map_err(|e| HttpError::new(HttpErrorKind::Tls, format!("Invalid TLS server name: {e}")))?;
    let connection = rustls::ClientConnection::new(config, server_name)
        .map_err(|e| HttpError::new(HttpErrorKind::Tls, format!("TLS handshake failed: {e}")))?;
    Ok(Box::new(rustls::StreamOwned::new(connection, tcp)))
}

/// A parsed HTTP response.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HttpResponse {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

impl HttpResponse {
    pub fn header(&self, name: &str) -> Option<&str> {
        let wanted = name.to_ascii_lowercase();
        self.headers
            .iter()
            .find(|(k, _)| k.eq_ignore_ascii_case(&wanted))
            .map(|(_, v)| v.as_str())
    }

    pub fn json(&self) -> Result<Value, HttpError> {
        let text = String::from_utf8_lossy(&self.body);
        serde_json::from_str(&text)
            .map_err(|e| HttpError::new(HttpErrorKind::Json, format!("Service returned invalid JSON: {e}")))
    }
}

fn header_end(buffer: &[u8]) -> Option<usize> {
    buffer.windows(4).position(|window| window == b"\r\n\r\n").map(|i| i + 4)
}

fn parse_head(buffer: &[u8], head_len: usize) -> Result<(u16, Vec<(String, String)>), HttpError> {
    let text = String::from_utf8_lossy(&buffer[..head_len]);
    let mut lines = text.split("\r\n");
    let status_line = lines.next().unwrap_or("");
    let mut parts = status_line.split_whitespace();
    let version = parts.next().unwrap_or("");
    if !version.starts_with("HTTP/1.") {
        return Err(protocol_error(format!("Service sent an unexpected status line: {status_line}")));
    }
    let status: u16 = parts
        .next()
        .and_then(|code| code.parse().ok())
        .ok_or_else(|| protocol_error(format!("Service sent an invalid status line: {status_line}")))?;
    let mut headers = Vec::new();
    for line in lines {
        if line.is_empty() {
            continue;
        }
        if let Some((name, value)) = line.split_once(':') {
            headers.push((name.trim().to_ascii_lowercase(), value.trim().to_string()));
        }
    }
    Ok((status, headers))
}

fn header_value<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
    headers.iter().find(|(k, _)| k == name).map(|(_, v)| v.as_str())
}

fn decode_chunked(mut data: &[u8]) -> Result<Vec<u8>, HttpError> {
    let mut out = Vec::new();
    loop {
        let line_end = data
            .windows(2)
            .position(|w| w == b"\r\n")
            .ok_or_else(|| protocol_error("Chunked response ended before the chunk size"))?;
        let size_line = String::from_utf8_lossy(&data[..line_end]);
        let size_text = size_line.split(';').next().unwrap_or("").trim();
        let size = usize::from_str_radix(size_text, 16)
            .map_err(|_| protocol_error("Chunked response has an invalid chunk size"))?;
        data = &data[line_end + 2..];
        if size == 0 {
            return Ok(out);
        }
        if data.len() < size + 2 {
            return Err(protocol_error("Chunked response ended inside a chunk"));
        }
        out.extend_from_slice(&data[..size]);
        data = &data[size + 2..];
    }
}

fn is_chunked(headers: &[(String, String)]) -> bool {
    header_value(headers, "transfer-encoding")
        .map(|v| v.to_ascii_lowercase().contains("chunked"))
        .unwrap_or(false)
}

/// Send one HTTP request and read the response.
pub fn request(
    base: &BaseUrl,
    method: &str,
    path: &str,
    body: Option<&[u8]>,
    timeout: Duration,
) -> Result<HttpResponse, HttpError> {
    let path = if path.is_empty() {
        "/".to_string()
    } else if path.starts_with('/') {
        path.to_string()
    } else {
        format!("/{path}")
    };
    let mut stream = base.connect(timeout)?;
    let mut head = format!(
        "{method} {path} HTTP/1.1\r\nHost: {}\r\nX-Formularly-Client: local\r\nAccept: application/json\r\nCache-Control: no-store\r\nConnection: close\r\n",
        base.authority()
    );
    if let Some(payload) = body {
        head.push_str("Content-Type: application/json\r\n");
        head.push_str(&format!("Content-Length: {}\r\n", payload.len()));
    }
    head.push_str("\r\n");
    stream
        .write_all(head.as_bytes())
        .map_err(|e| io_error("Could not send the request", e))?;
    if let Some(payload) = body {
        stream
            .write_all(payload)
            .map_err(|e| io_error("Could not send the request body", e))?;
    }
    let _ = stream.flush();

    let mut buffer: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 8192];
    let mut parsed_head: Option<(u16, Vec<(String, String)>, usize)> = None;
    loop {
        if let Some((status, ref headers, head_len)) = parsed_head {
            let body_len = buffer.len() - head_len;
            if is_chunked(headers) {
                if let Ok(decoded) = decode_chunked(&buffer[head_len..]) {
                    return Ok(HttpResponse { status, headers: headers.clone(), body: decoded });
                }
            } else if let Some(length) = header_value(headers, "content-length").and_then(|v| v.parse::<usize>().ok()) {
                if body_len >= length {
                    let body = buffer[head_len..head_len + length].to_vec();
                    return Ok(HttpResponse { status, headers: headers.clone(), body });
                }
            }
        }
        let read = match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(io_error("Could not read the response", e)),
        };
        buffer.extend_from_slice(&chunk[..read]);
        if buffer.len() > MAX_RESPONSE_BYTES {
            return Err(HttpError::new(
                HttpErrorKind::TooLarge,
                "The service response is larger than the supported limit",
            ));
        }
        if parsed_head.is_none() {
            if let Some(head_len) = header_end(&buffer) {
                let (status, headers) = parse_head(&buffer, head_len)?;
                parsed_head = Some((status, headers, head_len));
            }
        }
    }
    let Some((status, headers, head_len)) = parsed_head else {
        return Err(protocol_error("The service closed the connection before sending a response"));
    };
    let raw_body = &buffer[head_len..];
    let body = if is_chunked(&headers) {
        decode_chunked(raw_body)?
    } else if let Some(length) = header_value(&headers, "content-length").and_then(|v| v.parse::<usize>().ok()) {
        if raw_body.len() < length {
            return Err(protocol_error("The response ended before Content-Length bytes were received"));
        }
        raw_body[..length].to_vec()
    } else {
        raw_body.to_vec()
    };
    Ok(HttpResponse { status, headers, body })
}

/// `GET` a JSON document; returns the status code and parsed body.
pub fn get_json(base: &BaseUrl, path: &str, timeout: Duration) -> Result<(u16, Value), HttpError> {
    let response = request(base, "GET", path, None, timeout)?;
    let value = if response.body.is_empty() {
        Value::Null
    } else {
        response.json()?
    };
    Ok((response.status, value))
}

/// `POST` a JSON document; returns the status code and parsed body.
pub fn post_json(base: &BaseUrl, path: &str, body: &Value, timeout: Duration) -> Result<(u16, Value), HttpError> {
    let payload = serde_json::to_vec(body)
        .map_err(|e| HttpError::new(HttpErrorKind::Json, format!("Could not encode the request: {e}")))?;
    let response = request(base, "POST", path, Some(&payload), timeout)?;
    let value = if response.body.is_empty() {
        Value::Null
    } else {
        response.json()?
    };
    Ok((response.status, value))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::net::TcpListener;
    use std::thread;

    fn serve_once(response: &'static [u8]) -> (BaseUrl, thread::JoinHandle<String>) {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let handle = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = Vec::new();
            let mut buf = [0u8; 4096];
            loop {
                let n = stream.read(&mut buf).unwrap();
                if n == 0 {
                    break;
                }
                request.extend_from_slice(&buf[..n]);
                if request.windows(4).any(|w| w == b"\r\n\r\n") {
                    let text = String::from_utf8_lossy(&request).to_string();
                    if let Some(length) = text
                        .lines()
                        .find_map(|line| line.strip_prefix("Content-Length: "))
                        .and_then(|v| v.trim().parse::<usize>().ok())
                    {
                        let head_len = request.windows(4).position(|w| w == b"\r\n\r\n").unwrap() + 4;
                        if request.len() >= head_len + length {
                            break;
                        }
                    } else {
                        break;
                    }
                }
            }
            stream.write_all(response).unwrap();
            stream.flush().unwrap();
            String::from_utf8_lossy(&request).to_string()
        });
        (BaseUrl::parse(&format!("http://127.0.0.1:{port}")).unwrap(), handle)
    }

    #[test]
    fn parses_base_urls() {
        let base = BaseUrl::parse("http://127.0.0.1:8000/").unwrap();
        assert_eq!(base.scheme, "http");
        assert_eq!(base.host, "127.0.0.1");
        assert_eq!(base.port, 8000);
        assert_eq!(base.origin(), "http://127.0.0.1:8000");
        assert_eq!(base.authority(), "127.0.0.1:8000");

        let https = BaseUrl::parse("https://localhost").unwrap();
        assert_eq!(https.port, 443);
        let v6 = BaseUrl::parse("http://[::1]:9000").unwrap();
        assert_eq!(v6.host, "::1");
        assert_eq!(v6.authority(), "[::1]:9000");

        for bad in [
            "ftp://host",
            "http://user@host",
            "http://host/?q=1",
            "http://host/#frag",
            "http://host/path",
            "http://host:0",
            "http://host:notaport",
            "http://",
            "localhost:8000",
        ] {
            assert!(BaseUrl::parse(bad).is_err(), "expected rejection for {bad}");
        }
    }

    #[test]
    fn gets_json_and_sends_headers() {
        let body = "{\"ok\":true,\"name\":\"Formul\"}";
        let response = format!(
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{}",
            body.len(),
            body
        );
        let (base, handle) = serve_once(Box::leak(response.into_boxed_str()).as_bytes());
        let (status, value) = get_json(&base, "/api/health", Duration::from_secs(2)).unwrap();
        assert_eq!(status, 200);
        assert_eq!(value["ok"], json!(true));
        let request = handle.join().unwrap();
        assert!(request.starts_with("GET /api/health HTTP/1.1\r\n"));
        assert!(request.contains("Host: 127.0.0.1:"));
        assert!(request.contains("Accept: application/json"));
        assert!(request.contains("Cache-Control: no-store"));
    }

    #[test]
    fn posts_json_with_content_length() {
        let body = "{\"ok\":true,\"token\":\"fq1.a.b\"}";
        let response = format!(
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{}",
            body.len(),
            body
        );
        let (base, handle) = serve_once(Box::leak(response.into_boxed_str()).as_bytes());
        let (status, value) = post_json(
            &base,
            "/api/open/request",
            &json!({"equationId": "eq_1", "host": "app"}),
            Duration::from_secs(2),
        )
        .unwrap();
        assert_eq!(status, 200);
        assert_eq!(value["token"], json!("fq1.a.b"));
        let request = handle.join().unwrap();
        assert!(request.starts_with("POST /api/open/request HTTP/1.1\r\n"));
        assert!(request.contains("Content-Type: application/json"));
        assert!(request.contains("\"equationId\":\"eq_1\""));
    }

    #[test]
    fn decodes_chunked_responses() {
        let response = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n7\r\n{\"ok\":t\r\n4\r\nrue}\r\n0\r\n\r\n";
        let (base, handle) = serve_once(response);
        let (status, value) = get_json(&base, "/api/health", Duration::from_secs(2)).unwrap();
        assert_eq!(status, 200);
        assert_eq!(value, json!({"ok": true}));
        let _ = handle.join();
    }

    #[test]
    fn reports_status_and_invalid_json() {
        let response = b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\n\r\nnot found";
        let (base, handle) = serve_once(response);
        let response = request(&base, "GET", "/missing", None, Duration::from_secs(2)).unwrap();
        assert_eq!(response.status, 404);
        assert_eq!(response.header("content-length"), Some("9"));
        assert!(response.json().is_err());
        let _ = handle.join();
    }

    #[test]
    fn reports_connection_refused_quickly() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let base = BaseUrl::parse(&format!("http://127.0.0.1:{port}")).unwrap();
        let started = std::time::Instant::now();
        let error = get_json(&base, "/api/health", Duration::from_millis(300)).unwrap_err();
        assert_eq!(error.kind, HttpErrorKind::Io);
        assert!(started.elapsed() < Duration::from_secs(2));
    }

    #[test]
    fn reports_truncated_and_malformed_responses() {
        let (base, handle) = serve_once(b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nshort");
        let error = request(&base, "GET", "/api/health", None, Duration::from_secs(2)).unwrap_err();
        assert_eq!(error.kind, HttpErrorKind::Protocol);
        let _ = handle.join();

        let (base, handle) = serve_once(b"NOT HTTP\r\n\r\n");
        let error = request(&base, "GET", "/api/health", None, Duration::from_secs(2)).unwrap_err();
        assert_eq!(error.kind, HttpErrorKind::Protocol);
        let _ = handle.join();

        let (base, handle) = serve_once(b"");
        let error = request(&base, "GET", "/api/health", None, Duration::from_secs(2)).unwrap_err();
        assert_eq!(error.kind, HttpErrorKind::Protocol);
        let _ = handle.join();
    }

    #[cfg(feature = "tls")]
    #[test]
    fn https_requests_accept_the_self_signed_local_certificate() {
        use rustls::pki_types::{PrivateKeyDer, PrivatePkcs8KeyDer};
        let certified = rcgen::generate_simple_self_signed(vec!["localhost".to_string(), "127.0.0.1".to_string()]).unwrap();
        let cert = certified.cert.der().clone();
        let key = PrivateKeyDer::Pkcs8(PrivatePkcs8KeyDer::from(certified.key_pair.serialize_der()));
        #[allow(deprecated)]
        let provider = Arc::new(rustls::crypto::ring::default_provider());
        let config = rustls::ServerConfig::builder_with_provider(provider)
            .with_safe_default_protocol_versions()
            .unwrap()
            .with_no_client_auth()
            .with_single_cert(vec![cert], key)
            .unwrap();
        let config = Arc::new(config);
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let handle = thread::spawn(move || {
            let (tcp, _) = listener.accept().unwrap();
            let connection = rustls::ServerConnection::new(config).unwrap();
            let mut stream = rustls::StreamOwned::new(connection, tcp);
            let mut buffer = [0u8; 2048];
            let _ = stream.read(&mut buffer).unwrap();
            let body = "{\"ok\":true}";
            let response = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            );
            stream.write_all(response.as_bytes()).unwrap();
            let _ = stream.flush();
        });
        let base = BaseUrl::parse(&format!("https://127.0.0.1:{port}")).unwrap();
        let (status, value) = get_json(&base, "/api/health", Duration::from_secs(5)).unwrap();
        assert_eq!(status, 200);
        assert_eq!(value, json!({"ok": true}));
        handle.join().unwrap();
    }

    #[test]
    fn decodes_chunked_bodies_directly() {
        assert_eq!(decode_chunked(b"3\r\nabc\r\n0\r\n\r\n").unwrap(), b"abc");
        assert_eq!(decode_chunked(b"4;ext=1\r\nabcd\r\n0\r\n\r\n").unwrap(), b"abcd");
        assert!(decode_chunked(b"zz\r\n").is_err());
        assert!(decode_chunked(b"5\r\nab\r\n").is_err());
    }
}
