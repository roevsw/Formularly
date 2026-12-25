//! Minimal HTTP/1.1 server and client helpers built on the standard library.
//!
//! The native application only needs a small, predictable subset: JSON API
//! calls on loopback, static files, and short request/response exchanges
//! between the command line, the local server and the Office readiness check.

use crate::args::{CliError, CliResult};
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::Duration;

pub const MAX_HEADER_BYTES: usize = 65_536;
pub const MAX_BODY_BYTES: usize = 30 * 1024 * 1024;

#[derive(Debug, Clone)]
pub struct HttpRequest {
    pub method: String,
    pub target: String,
    pub path: String,
    pub query: String,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

impl HttpRequest {
    pub fn header(&self, name: &str) -> Option<&str> {
        let needle = name.to_ascii_lowercase();
        self.headers
            .iter()
            .find(|(key, _)| key.to_ascii_lowercase() == needle)
            .map(|(_, value)| value.as_str())
    }

    pub fn body_text(&self) -> String {
        String::from_utf8_lossy(&self.body).to_string()
    }
}

#[derive(Debug, Clone)]
pub struct HttpResponse {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

pub fn reason_phrase(status: u16) -> &'static str {
    match status {
        200 => "OK",
        204 => "No Content",
        206 => "Partial Content",
        304 => "Not Modified",
        400 => "Bad Request",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        409 => "Conflict",
        413 => "Payload Too Large",
        415 => "Unsupported Media Type",
        416 => "Range Not Satisfiable",
        422 => "Unprocessable Entity",
        429 => "Too Many Requests",
        500 => "Internal Server Error",
        503 => "Service Unavailable",
        _ => "Status",
    }
}

impl HttpResponse {
    pub fn new(status: u16, content_type: &str, body: Vec<u8>) -> Self {
        HttpResponse {
            status,
            headers: vec![("Content-Type".to_string(), content_type.to_string())],
            body,
        }
    }

    pub fn json(status: u16, value: &serde_json::Value) -> Self {
        let text = serde_json::to_string(value).unwrap_or_else(|_| "{}".to_string());
        Self::new(status, "application/json; charset=utf-8", text.into_bytes())
    }

    pub fn text(status: u16, text: &str) -> Self {
        Self::new(status, "text/plain; charset=utf-8", text.as_bytes().to_vec())
    }

    pub fn with_header(mut self, name: &str, value: &str) -> Self {
        self.headers.push((name.to_string(), value.to_string()));
        self
    }

    pub fn write_to<W: Write>(&self, stream: &mut W, include_body: bool) -> std::io::Result<()> {
        let mut head = format!(
            "HTTP/1.1 {} {}\r\n",
            self.status,
            reason_phrase(self.status)
        );
        let mut has_length = false;
        for (name, value) in &self.headers {
            if name.eq_ignore_ascii_case("content-length") {
                has_length = true;
            }
            head.push_str(&format!("{name}: {value}\r\n"));
        }
        if !has_length {
            head.push_str(&format!("Content-Length: {}\r\n", self.body.len()));
        }
        head.push_str("Connection: close\r\n\r\n");
        stream.write_all(head.as_bytes())?;
        if include_body && !self.body.is_empty() {
            stream.write_all(&self.body)?;
        }
        stream.flush()
    }
}

fn find_header_end(buffer: &[u8]) -> Option<usize> {
    buffer.windows(4).position(|window| window == b"\r\n\r\n")
}

/// Read one HTTP request from a stream. Returns `Ok(None)` on a clean close.
pub fn read_request<R: Read>(stream: &mut R) -> CliResult<Option<HttpRequest>> {
    let mut buffer: Vec<u8> = Vec::with_capacity(4096);
    let mut chunk = [0u8; 4096];
    let header_end;
    loop {
        if let Some(position) = find_header_end(&buffer) {
            header_end = position;
            break;
        }
        if buffer.len() > MAX_HEADER_BYTES {
            return Err(CliError::usage("request headers are too large"));
        }
        match stream.read(&mut chunk) {
            Ok(0) => {
                if buffer.is_empty() {
                    return Ok(None);
                }
                return Err(CliError::usage("incomplete HTTP request"));
            }
            Ok(count) => buffer.extend_from_slice(&chunk[..count]),
            Err(error) if error.kind() == std::io::ErrorKind::WouldBlock || error.kind() == std::io::ErrorKind::TimedOut => {
                if buffer.is_empty() {
                    return Ok(None);
                }
                return Err(CliError::usage("timed out reading request"));
            }
            Err(error) => return Err(CliError::failure(format!("read error: {error}"))),
        }
    }
    let head = String::from_utf8_lossy(&buffer[..header_end]).to_string();
    let mut lines = head.split("\r\n");
    let request_line = lines.next().unwrap_or("");
    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or("").to_ascii_uppercase();
    let target = parts.next().unwrap_or("/").to_string();
    if method.is_empty() || target.is_empty() {
        return Err(CliError::usage("malformed HTTP request line"));
    }
    let (path, query) = match target.split_once('?') {
        Some((path, query)) => (path.to_string(), query.to_string()),
        None => (target.clone(), String::new()),
    };
    let mut headers = Vec::new();
    for line in lines {
        if line.is_empty() {
            continue;
        }
        if let Some((name, value)) = line.split_once(':') {
            headers.push((name.trim().to_string(), value.trim().to_string()));
        }
    }
    let content_length = headers
        .iter()
        .find(|(name, _)| name.eq_ignore_ascii_case("content-length"))
        .and_then(|(_, value)| value.trim().parse::<usize>().ok())
        .unwrap_or(0);
    if content_length > MAX_BODY_BYTES {
        return Err(CliError::with_code(413, "request body is too large"));
    }
    let mut body: Vec<u8> = buffer[header_end + 4..].to_vec();
    while body.len() < content_length {
        let want = (content_length - body.len()).min(chunk.len());
        match stream.read(&mut chunk[..want]) {
            Ok(0) => break,
            Ok(count) => body.extend_from_slice(&chunk[..count]),
            Err(error) => return Err(CliError::failure(format!("read error: {error}"))),
        }
    }
    body.truncate(content_length);
    Ok(Some(HttpRequest { method, target, path, query, headers, body }))
}

/// Percent-decode a URL path component.
pub fn percent_decode(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut index = 0usize;
    while index < bytes.len() {
        if bytes[index] == b'%' && index + 2 < bytes.len() {
            let hex = std::str::from_utf8(&bytes[index + 1..index + 3]).unwrap_or("");
            if let Ok(value) = u8::from_str_radix(hex, 16) {
                out.push(value);
                index += 3;
                continue;
            }
        }
        out.push(bytes[index]);
        index += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

/// Parse a query string into decoded key/value pairs.
pub fn parse_query(query: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    for pair in query.split('&') {
        if pair.is_empty() {
            continue;
        }
        let (key, value) = match pair.split_once('=') {
            Some((key, value)) => (key, value),
            None => (pair, ""),
        };
        out.push((
            percent_decode(&key.replace('+', " ")),
            percent_decode(&value.replace('+', " ")),
        ));
    }
    out
}

/// Parsed absolute URL for client requests.
#[derive(Debug, Clone)]
pub struct Url {
    pub scheme: String,
    pub host: String,
    pub port: u16,
    pub path: String,
    pub query: String,
}

pub fn parse_url(url: &str) -> CliResult<Url> {
    let (scheme, rest) = url
        .split_once("://")
        .ok_or_else(|| CliError::usage(format!("invalid URL: {url}")))?;
    let scheme = scheme.to_ascii_lowercase();
    let default_port = match scheme.as_str() {
        "http" => 80,
        "https" => 443,
        _ => return Err(CliError::usage(format!("unsupported URL scheme: {scheme}"))),
    };
    let (authority, path_query) = match rest.find('/') {
        Some(position) => (&rest[..position], &rest[position..]),
        None => (rest, "/"),
    };
    let (host, port) = if let Some(stripped) = authority.strip_prefix('[') {
        let end = stripped
            .find(']')
            .ok_or_else(|| CliError::usage(format!("invalid URL host: {url}")))?;
        let host = stripped[..end].to_string();
        let rest = &stripped[end + 1..];
        let port = if let Some(port_text) = rest.strip_prefix(':') {
            port_text
                .parse::<u16>()
                .map_err(|_| CliError::usage(format!("invalid URL port: {url}")))?
        } else {
            default_port
        };
        (host, port)
    } else if let Some((host, port_text)) = authority.rsplit_once(':') {
        let port = port_text
            .parse::<u16>()
            .map_err(|_| CliError::usage(format!("invalid URL port: {url}")))?;
        (host.to_string(), port)
    } else {
        (authority.to_string(), default_port)
    };
    let (path, query) = match path_query.split_once('?') {
        Some((path, query)) => (path.to_string(), query.to_string()),
        None => (path_query.to_string(), String::new()),
    };
    Ok(Url { scheme, host, port, path, query })
}

/// Perform an HTTP(S) request and return status, headers and body.
pub fn request(
    method: &str,
    url: &str,
    headers: &[(&str, &str)],
    body: &[u8],
    timeout: Duration,
) -> CliResult<(u16, Vec<(String, String)>, Vec<u8>)> {
    let parsed = parse_url(url)?;
    let address = format!("{}:{}", parsed.host, parsed.port);
    let resolved = address
        .to_socket_addrs()
        .map_err(|error| CliError::failure(format!("cannot resolve {address}: {error}")))?
        .next()
        .ok_or_else(|| CliError::failure(format!("cannot resolve {address}")))?;
    let stream = TcpStream::connect_timeout(&resolved, timeout)
        .map_err(|error| CliError::failure(format!("cannot connect to {address}: {error}")))?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));

    let target = if parsed.query.is_empty() {
        parsed.path.clone()
    } else {
        format!("{}?{}", parsed.path, parsed.query)
    };
    let mut head = format!(
        "{method} {target} HTTP/1.1\r\nHost: {}:{}\r\nX-Formularly-Client: local\r\nConnection: close\r\n",
        parsed.host, parsed.port
    );
    let mut has_length = false;
    for (name, value) in headers {
        if name.eq_ignore_ascii_case("content-length") {
            has_length = true;
        }
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    if !body.is_empty() && !has_length {
        head.push_str(&format!("Content-Length: {}\r\n", body.len()));
    }
    head.push_str("\r\n");

    let mut response_bytes: Vec<u8> = Vec::new();
    if parsed.scheme == "https" {
        let mut tls = crate::tls::connect(&parsed.host, stream)?;
        tls.write_all(head.as_bytes())
            .and_then(|_| tls.write_all(body))
            .and_then(|_| tls.flush())
            .map_err(|error| CliError::failure(format!("TLS write failed: {error}")))?;
        let _ = read_response_body(&mut tls, &mut response_bytes);
    } else {
        let mut stream = stream;
        stream
            .write_all(head.as_bytes())
            .and_then(|_| stream.write_all(body))
            .and_then(|_| stream.flush())
            .map_err(|error| CliError::failure(format!("write failed: {error}")))?;
        let _ = read_response_body(&mut stream, &mut response_bytes);
    }
    parse_response(&response_bytes)
}

/// Read a complete HTTP response, stopping as soon as the declared body is in.
fn read_response_body<R: Read>(stream: &mut R, out: &mut Vec<u8>) -> std::io::Result<()> {
    let mut chunk = [0u8; 4096];
    loop {
        if response_complete(out) {
            return Ok(());
        }
        match stream.read(&mut chunk) {
            Ok(0) => return Ok(()),
            Ok(count) => out.extend_from_slice(&chunk[..count]),
            Err(error) if error.kind() == std::io::ErrorKind::WouldBlock || error.kind() == std::io::ErrorKind::TimedOut => {
                return Ok(())
            }
            Err(error) => {
                if response_complete(out) {
                    return Ok(());
                }
                return Err(error);
            }
        }
    }
}

fn response_complete(bytes: &[u8]) -> bool {
    let Some(header_end) = find_header_end(bytes) else { return false };
    let head = String::from_utf8_lossy(&bytes[..header_end]);
    let mut content_length: Option<usize> = None;
    let mut chunked = false;
    for line in head.split("\r\n").skip(1) {
        if let Some((name, value)) = line.split_once(':') {
            if name.trim().eq_ignore_ascii_case("content-length") {
                content_length = value.trim().parse::<usize>().ok();
            }
            if name.trim().eq_ignore_ascii_case("transfer-encoding") && value.to_ascii_lowercase().contains("chunked") {
                chunked = true;
            }
        }
    }
    let body = &bytes[header_end + 4..];
    if chunked {
        body.windows(5).any(|window| window == b"0\r\n\r\n")
    } else if let Some(length) = content_length {
        body.len() >= length
    } else {
        false
    }
}

fn parse_response(bytes: &[u8]) -> CliResult<(u16, Vec<(String, String)>, Vec<u8>)> {
    let Some(header_end) = find_header_end(bytes) else {
        return Err(CliError::failure("server returned an incomplete response"));
    };
    let head = String::from_utf8_lossy(&bytes[..header_end]).to_string();
    let mut lines = head.split("\r\n");
    let status_line = lines.next().unwrap_or("");
    let status = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|value| value.parse::<u16>().ok())
        .ok_or_else(|| CliError::failure(format!("invalid HTTP status line: {status_line:?}")))?;
    let mut headers = Vec::new();
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            headers.push((name.trim().to_string(), value.trim().to_string()));
        }
    }
    let mut body = bytes[header_end + 4..].to_vec();
    let chunked = headers
        .iter()
        .any(|(name, value)| name.eq_ignore_ascii_case("transfer-encoding") && value.to_ascii_lowercase().contains("chunked"));
    if chunked {
        body = decode_chunked(&body)?;
    }
    Ok((status, headers, body))
}

fn decode_chunked(data: &[u8]) -> CliResult<Vec<u8>> {
    let mut out = Vec::new();
    let mut offset = 0usize;
    loop {
        let Some(line_end) = data[offset..].windows(2).position(|window| window == b"\r\n") else {
            break;
        };
        let line = String::from_utf8_lossy(&data[offset..offset + line_end]);
        let size = usize::from_str_radix(line.split(';').next().unwrap_or("").trim(), 16)
            .map_err(|_| CliError::failure("invalid chunked response"))?;
        offset += line_end + 2;
        if size == 0 {
            break;
        }
        if offset + size > data.len() {
            return Err(CliError::failure("truncated chunked response"));
        }
        out.extend_from_slice(&data[offset..offset + size]);
        offset += size + 2;
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decodes_paths_and_queries() {
        assert_eq!(percent_decode("a%20b%2Fc"), "a b/c");
        assert_eq!(percent_decode("plain"), "plain");
        let query = parse_query("file=%2Ftmp%2Fx.tex&mode=window&flag");
        assert_eq!(query[0], ("file".to_string(), "/tmp/x.tex".to_string()));
        assert_eq!(query[1], ("mode".to_string(), "window".to_string()));
        assert_eq!(query[2], ("flag".to_string(), String::new()));
    }

    #[test]
    fn parses_absolute_urls() {
        let url = parse_url("http://127.0.0.1:8080/api/health?x=1").unwrap();
        assert_eq!(url.scheme, "http");
        assert_eq!(url.host, "127.0.0.1");
        assert_eq!(url.port, 8080);
        assert_eq!(url.path, "/api/health");
        assert_eq!(url.query, "x=1");
        let https = parse_url("https://localhost/").unwrap();
        assert_eq!(https.port, 443);
        assert_eq!(https.path, "/");
        assert!(parse_url("ftp://example.com").is_err());
        assert!(parse_url("not a url").is_err());
    }

    #[test]
    fn detects_complete_responses_and_chunks() {
        assert!(response_complete(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"));
        assert!(!response_complete(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n{}"));
        assert!(!response_complete(b"HTTP/1.1 200 OK\r\n"));
        let chunked = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n";
        assert!(response_complete(chunked));
        let (_, _, body) = parse_response(chunked).unwrap();
        assert_eq!(body, b"{}");
    }

    #[test]
    fn response_writer_emits_status_and_headers() {
        let response = HttpResponse::json(200, &serde_json::json!({"ok": true})).with_header("X-Test", "1");
        let mut buffer = Vec::new();
        response.write_to(&mut buffer, true).unwrap();
        let text = String::from_utf8_lossy(&buffer);
        assert!(text.starts_with("HTTP/1.1 200 OK\r\n"));
        assert!(text.contains("Content-Type: application/json; charset=utf-8"));
        assert!(text.contains("X-Test: 1"));
        assert!(text.ends_with("{\"ok\":true}"));
        let mut head_only = Vec::new();
        response.write_to(&mut head_only, false).unwrap();
        assert!(!String::from_utf8_lossy(&head_only).contains("{\"ok\":true}"));
    }
}
