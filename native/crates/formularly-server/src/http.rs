//! Minimal HTTP/1.1 server and client-side request/response types built on
//! the standard library.
//!
//! The server handles persistent connections, `Content-Length` and chunked
//! request bodies, `Expect: 100-continue`, HEAD requests and streamed
//! responses (used by server-sent events). It binds on any host and port,
//! including port 0 for tests, and stops within a few milliseconds.

use crate::util::{http_date, now_unix_i64};
use serde_json::Value;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::Arc;
use std::thread::{self, JoinHandle};
use std::time::Duration;

/// Maximum size of the request line plus all headers.
pub const MAX_HEADER_BYTES: usize = 64 * 1024;
/// Default maximum request body accepted by the server.
pub const DEFAULT_MAX_BODY_BYTES: usize = 30 * 1024 * 1024;
const MAX_CONNECTIONS: usize = 128;
const IDLE_TIMEOUT: Duration = Duration::from_secs(20);
/// How long a closing connection stays in the lingering close, waiting for
/// the peer to close its side after the response and our FIN are out.
const LINGER_TIMEOUT: Duration = Duration::from_secs(5);
/// Upper bound on bytes discarded while waiting for the peer's close.
const MAX_LINGER_BYTES: usize = 64 * 1024;

/// Header list with case-insensitive lookups that keeps insertion order.
#[derive(Debug, Clone, Default)]
pub struct Headers {
    items: Vec<(String, String)>,
}

impl Headers {
    pub fn new() -> Self {
        Self { items: Vec::new() }
    }

    fn normalize(name: &str) -> String {
        name.trim().to_ascii_lowercase()
    }

    pub fn get(&self, name: &str) -> Option<&str> {
        let key = Self::normalize(name);
        self.items
            .iter()
            .rev()
            .find(|(k, _)| *k == key)
            .map(|(_, v)| v.as_str())
    }

    pub fn get_all(&self, name: &str) -> Vec<&str> {
        let key = Self::normalize(name);
        self.items
            .iter()
            .filter(|(k, _)| *k == key)
            .map(|(_, v)| v.as_str())
            .collect()
    }

    pub fn contains(&self, name: &str) -> bool {
        self.get(name).is_some()
    }

    /// Replace any existing value for `name`.
    pub fn set(&mut self, name: &str, value: impl Into<String>) {
        let key = Self::normalize(name);
        let value = value.into();
        self.items.retain(|(k, _)| *k != key);
        self.items.push((key, value));
    }

    /// Append a value without replacing earlier ones.
    pub fn append(&mut self, name: &str, value: impl Into<String>) {
        self.items.push((Self::normalize(name), value.into()));
    }

    pub fn remove(&mut self, name: &str) {
        let key = Self::normalize(name);
        self.items.retain(|(k, _)| *k != key);
    }

    pub fn iter(&self) -> impl Iterator<Item = (&str, &str)> {
        self.items.iter().map(|(k, v)| (k.as_str(), v.as_str()))
    }
}

/// A parsed HTTP request.
#[derive(Debug, Clone)]
pub struct Request {
    pub method: String,
    /// Raw request target exactly as received (path plus optional query).
    pub target: String,
    /// Raw path before the query string.
    pub path: String,
    /// Raw query string without the leading `?`.
    pub query: String,
    pub version: String,
    pub headers: Headers,
    pub body: Vec<u8>,
    pub peer: Option<SocketAddr>,
}

impl Request {
    pub fn new(method: &str, target: &str) -> Self {
        let (raw_path, query) = match target.split_once('?') {
            Some((p, q)) => (p.to_string(), q.to_string()),
            None => (target.to_string(), String::new()),
        };
        Self {
            method: method.to_ascii_uppercase(),
            target: target.to_string(),
            path: raw_path,
            query,
            version: "HTTP/1.1".into(),
            headers: Headers::new(),
            body: Vec::new(),
            peer: None,
        }
    }

    pub fn header(&self, name: &str) -> Option<&str> {
        self.headers.get(name)
    }

    /// Percent-decoded request path.
    pub fn decoded_path(&self) -> String {
        crate::util::percent_decode(&self.path)
    }

    pub fn query_get(&self, key: &str) -> Option<String> {
        crate::util::query_get(&self.query, key)
    }

    /// Parse the body as JSON. An empty body is treated as `{}` like the
    /// original API server did.
    pub fn json_body(&self) -> Result<Value, String> {
        if self.body.is_empty() {
            return Ok(Value::Object(serde_json::Map::new()));
        }
        let text = std::str::from_utf8(&self.body).map_err(|e| format!("Invalid JSON body: {e}"))?;
        serde_json::from_str(text).map_err(|e| format!("Invalid JSON body: {e}"))
    }
}

/// Response body: a fixed byte buffer, nothing, or a streaming writer run by
/// the connection thread (server-sent events).
pub enum Body {
    Bytes(Vec<u8>),
    Empty,
    Stream(Box<dyn FnOnce(&mut dyn Write) + Send>),
}

impl std::fmt::Debug for Body {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Body::Bytes(bytes) => write!(f, "Body::Bytes({} bytes)", bytes.len()),
            Body::Empty => write!(f, "Body::Empty"),
            Body::Stream(_) => write!(f, "Body::Stream"),
        }
    }
}

/// A complete HTTP response.
#[derive(Debug)]
pub struct Response {
    pub status: u16,
    pub headers: Headers,
    pub body: Body,
}

impl Response {
    pub fn new(status: u16) -> Self {
        Self {
            status,
            headers: Headers::new(),
            body: Body::Empty,
        }
    }

    pub fn json(status: u16, value: &Value) -> Self {
        let text = serde_json::to_string(value).unwrap_or_else(|_| "{}".into());
        Self::text(status, "application/json; charset=utf-8", &text)
    }

    pub fn text(status: u16, content_type: &str, text: &str) -> Self {
        let mut response = Self::new(status);
        response
            .headers
            .set("Content-Type", content_type.to_string());
        response.body = Body::Bytes(text.as_bytes().to_vec());
        response
    }

    pub fn bytes(status: u16, content_type: &str, data: Vec<u8>) -> Self {
        let mut response = Self::new(status);
        response
            .headers
            .set("Content-Type", content_type.to_string());
        response.body = Body::Bytes(data);
        response
    }

    pub fn stream(status: u16, content_type: &str, writer: impl FnOnce(&mut dyn Write) + Send + 'static) -> Self {
        let mut response = Self::new(status);
        response
            .headers
            .set("Content-Type", content_type.to_string());
        response.body = Body::Stream(Box::new(writer));
        response
    }

    pub fn header(mut self, name: &str, value: impl Into<String>) -> Self {
        self.headers.set(name, value);
        self
    }

    pub fn with_json(mut self, value: &Value) -> Self {
        self.headers
            .set("Content-Type", "application/json; charset=utf-8".to_string());
        self.body = Body::Bytes(serde_json::to_vec(value).unwrap_or_default());
        self
    }
}

pub fn reason_phrase(status: u16) -> &'static str {
    match status {
        100 => "Continue",
        200 => "OK",
        201 => "Created",
        202 => "Accepted",
        204 => "No Content",
        206 => "Partial Content",
        301 => "Moved Permanently",
        302 => "Found",
        303 => "See Other",
        304 => "Not Modified",
        307 => "Temporary Redirect",
        308 => "Permanent Redirect",
        400 => "Bad Request",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        409 => "Conflict",
        410 => "Gone",
        413 => "Payload Too Large",
        414 => "URI Too Long",
        415 => "Unsupported Media Type",
        416 => "Range Not Satisfiable",
        422 => "Unprocessable Entity",
        429 => "Too Many Requests",
        500 => "Internal Server Error",
        501 => "Not Implemented",
        502 => "Bad Gateway",
        503 => "Service Unavailable",
        504 => "Gateway Timeout",
        _ => "Status",
    }
}

/// Something that turns a request into a response.
pub trait HttpHandler: Send + Sync {
    fn handle(&self, request: &Request) -> Response;
}

/// Settings for a listening server.
#[derive(Debug, Clone)]
pub struct ServerOptions {
    pub host: String,
    pub port: u16,
    pub max_body_bytes: usize,
    pub quiet: bool,
}

impl Default for ServerOptions {
    fn default() -> Self {
        Self {
            host: "127.0.0.1".into(),
            port: 8000,
            max_body_bytes: DEFAULT_MAX_BODY_BYTES,
            quiet: false,
        }
    }
}

/// A bound HTTP server. Call [`Server::serve`] to run it on the current
/// thread or [`Server::spawn`] to run it in the background.
pub struct Server {
    listener: TcpListener,
    addr: SocketAddr,
    handler: Arc<dyn HttpHandler>,
    shutdown: Arc<AtomicBool>,
    options: ServerOptions,
    active: Arc<AtomicUsize>,
}

/// A running server thread.
pub struct ServerHandle {
    pub addr: SocketAddr,
    shutdown: Arc<AtomicBool>,
    join: Option<JoinHandle<()>>,
}

impl ServerHandle {
    pub fn port(&self) -> u16 {
        self.addr.port()
    }

    pub fn url(&self) -> String {
        format!("http://{}:{}", self.addr.ip(), self.addr.port())
    }

    pub fn shutdown(&mut self) {
        self.shutdown.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

impl Drop for ServerHandle {
    fn drop(&mut self) {
        self.shutdown.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

impl Server {
    pub fn bind(options: ServerOptions, handler: Arc<dyn HttpHandler>) -> io::Result<Server> {
        let listener = TcpListener::bind((options.host.as_str(), options.port))?;
        let addr = listener.local_addr()?;
        listener.set_nonblocking(true)?;
        Ok(Server {
            listener,
            addr,
            handler,
            shutdown: Arc::new(AtomicBool::new(false)),
            options,
            active: Arc::new(AtomicUsize::new(0)),
        })
    }

    pub fn local_addr(&self) -> SocketAddr {
        self.addr
    }

    /// Run the accept loop on the current thread until the process is
    /// interrupted or the shutdown flag is raised.
    pub fn serve(self) -> io::Result<()> {
        let Server {
            listener,
            addr,
            handler,
            shutdown,
            options,
            active,
        } = self;
        if !options.quiet {
            eprintln!(
                "Formularly {} -> http://{}:{}",
                formularly_core::PRODUCT_VERSION,
                addr.ip(),
                addr.port()
            );
        }
        while !shutdown.load(Ordering::SeqCst) {
            match listener.accept() {
                Ok((stream, peer)) => {
                    if active.load(Ordering::SeqCst) >= MAX_CONNECTIONS {
                        // Write the refusal and close gracefully on its own
                        // thread so the accept loop keeps running.
                        let mut stream = stream;
                        // Accepted sockets inherit the listener's non-blocking
                        // mode on Windows; serve them blocking.
                        stream.set_nonblocking(false).ok();
                        thread::spawn(move || {
                            let _ = write_simple(
                                &mut stream,
                                503,
                                "Service Unavailable",
                                "text/plain; charset=utf-8",
                                b"Too many connections",
                                false,
                            );
                            lingering_close(&mut stream);
                        });
                        continue;
                    }
                    active.fetch_add(1, Ordering::SeqCst);
                    let handler = Arc::clone(&handler);
                    let active = Arc::clone(&active);
                    let max_body = options.max_body_bytes;
                    let shutdown_conn = Arc::clone(&shutdown);
                    thread::spawn(move || {
                        let _guard = ActiveGuard(active);
                        let mut stream = stream;
                        // Accepted sockets inherit the listener's non-blocking
                        // mode on Windows; serve them blocking.
                        stream.set_nonblocking(false).ok();
                        stream.set_nodelay(true).ok();
                        stream.set_read_timeout(Some(IDLE_TIMEOUT)).ok();
                        stream.set_write_timeout(Some(Duration::from_secs(30))).ok();
                        let _ = serve_stream(&mut stream, Some(peer), handler.as_ref(), max_body, &shutdown_conn);
                        lingering_close(&mut stream);
                    });
                }
                Err(err) if err.kind() == io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(4));
                }
                Err(err) if err.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => {
                    thread::sleep(Duration::from_millis(20));
                }
            }
        }
        Ok(())
    }

    pub fn spawn(self) -> ServerHandle {
        let addr = self.addr;
        let shutdown = Arc::clone(&self.shutdown);
        let join = thread::spawn(move || {
            let _ = self.serve();
        });
        ServerHandle {
            addr,
            shutdown,
            join: Some(join),
        }
    }
}

/// Close a connection after its final response has been written.
///
/// Half-close the write side first so the response queued above is followed
/// by a FIN, then keep reading until the peer closes its side (or the linger
/// deadline passes).  The peer's FIN acknowledges the response, and any
/// bytes it had already sent are drained instead of being left in the
/// receive queue.  A socket dropped on a timer, before the peer has closed,
/// can make the peer's stack reset the connection and discard a response it
/// has already received.
fn lingering_close(stream: &mut TcpStream) {
    let _ = stream.flush();
    let _ = stream.shutdown(std::net::Shutdown::Write);
    let linger_deadline = std::time::Instant::now() + LINGER_TIMEOUT;
    let mut drained = 0usize;
    let mut sink = [0u8; 1024];
    loop {
        let remaining = match linger_deadline.checked_duration_since(std::time::Instant::now()) {
            Some(remaining) if !remaining.is_zero() => remaining,
            _ => break,
        };
        let _ = stream.set_read_timeout(Some(remaining));
        match std::io::Read::read(stream, &mut sink) {
            Ok(0) => break,
            Ok(count) => {
                drained = drained.saturating_add(count);
                if drained >= MAX_LINGER_BYTES {
                    break;
                }
            }
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => break,
        }
    }
}

struct ActiveGuard(Arc<AtomicUsize>);

impl Drop for ActiveGuard {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::SeqCst);
    }
}

/// Serve HTTP requests from one already-connected, blocking stream (a TCP
/// connection or a TLS session).
pub fn serve_stream<S: Read + Write>(
    stream: S,
    peer: Option<SocketAddr>,
    handler: &dyn HttpHandler,
    max_body: usize,
    shutdown: &AtomicBool,
) -> io::Result<()> {
    let mut reader = BufReader::new(stream);
    loop {
        if shutdown.load(Ordering::SeqCst) {
            break;
        }
        let line = match read_line_limited(&mut reader, MAX_HEADER_BYTES) {
            Ok(Some(line)) => line,
            Ok(None) => break,
            Err(_) => break,
        };
        if line.is_empty() || line == b"\r\n" || line == b"\n" {
            continue;
        }
        let request_line = String::from_utf8_lossy(&line).trim_end().to_string();
        let mut parts = request_line.split_whitespace();
        let method = parts.next().unwrap_or("").to_string();
        let target = parts.next().unwrap_or("/").to_string();
        let version = parts.next().unwrap_or("HTTP/1.1").to_string();
        if method.is_empty() {
            let _ = write_json_error(reader.get_mut(), 400, "bad_request", "Malformed request line");
            break;
        }
        if target.len() > 16 * 1024 {
            let _ = write_json_error(reader.get_mut(), 414, "uri_too_long", "Request target is too long");
            break;
        }
        let mut headers = Headers::new();
        let mut header_bytes = line.len();
        let mut bad_headers = false;
        loop {
            let header_line = match read_line_limited(&mut reader, MAX_HEADER_BYTES) {
                Ok(Some(l)) => l,
                Ok(None) => {
                    bad_headers = true;
                    break;
                }
                Err(_) => {
                    bad_headers = true;
                    break;
                }
            };
            header_bytes += header_line.len();
            if header_bytes > MAX_HEADER_BYTES {
                bad_headers = true;
                break;
            }
            let text = String::from_utf8_lossy(&header_line);
            let trimmed = text.trim_end_matches(['\r', '\n']);
            if trimmed.is_empty() {
                break;
            }
            match trimmed.split_once(':') {
                Some((name, value)) => headers.append(name.trim(), value.trim()),
                None => {
                    bad_headers = true;
                    break;
                }
            }
        }
        if bad_headers {
            let _ = write_json_error(reader.get_mut(), 400, "bad_request", "Malformed request headers");
            break;
        }
        let connection_close_requested = headers
            .get("connection")
            .map(|v| v.to_ascii_lowercase().contains("close"))
            .unwrap_or(false)
            || (version == "HTTP/1.0"
                && !headers
                    .get("connection")
                    .map(|v| v.to_ascii_lowercase().contains("keep-alive"))
                    .unwrap_or(false));

        // Body
        let mut body: Vec<u8> = Vec::new();
        let chunked = headers
            .get("transfer-encoding")
            .map(|v| v.to_ascii_lowercase().contains("chunked"))
            .unwrap_or(false);
        if chunked {
            match read_chunked_body(&mut reader, max_body) {
                Ok(data) => body = data,
                Err(ChunkError::TooLarge) => {
                    let _ = write_json_error(reader.get_mut(), 413, "request_too_large", "Request body is too large");
                    break;
                }
                Err(ChunkError::Malformed) => {
                    let _ = write_json_error(reader.get_mut(), 400, "bad_request", "Malformed chunked request body");
                    break;
                }
            }
        } else if let Some(raw_len) = headers.get("content-length") {
            let length: usize = match raw_len.trim().parse() {
                Ok(n) => n,
                Err(_) => {
                    let _ = write_json_error(reader.get_mut(), 400, "bad_request", "Invalid Content-Length header");
                    break;
                }
            };
            if length > max_body {
                let _ = write_json_error(reader.get_mut(), 413, "request_too_large", "Request body is too large");
                break;
            }
            if length > 0 {
                if headers
                    .get("expect")
                    .map(|v| v.eq_ignore_ascii_case("100-continue"))
                    .unwrap_or(false)
                {
                    let _ = reader.get_mut().write_all(b"HTTP/1.1 100 Continue\r\n\r\n");
                    let _ = reader.get_mut().flush();
                }
                body = vec![0u8; length];
                if reader.read_exact(&mut body).is_err() {
                    break;
                }
            }
        }

        let (path, query) = match target.split_once('?') {
            Some((p, q)) => (p.to_string(), q.to_string()),
            None => (target.clone(), String::new()),
        };
        let request = Request {
            method: method.to_ascii_uppercase(),
            target: target.clone(),
            path,
            query,
            version: version.clone(),
            headers,
            body,
            peer,
        };
        let response = handler.handle(&request);
        let is_head = request.method == "HEAD";
        let stream = reader.get_mut();
        let streaming = matches!(response.body, Body::Stream(_));
        let keep_alive = !connection_close_requested && !streaming && version != "HTTP/1.0";
        let write_result = write_response(stream, response, is_head, keep_alive, &request.path);
        if write_result.is_err() {
            break;
        }
        if !keep_alive {
            break;
        }
    }
    Ok(())
}

fn write_response<W: Write>(
    stream: &mut W,
    response: Response,
    is_head: bool,
    keep_alive: bool,
    request_path: &str,
) -> io::Result<()> {
    let Response {
        status,
        mut headers,
        body,
    } = response;
    let mut out = Vec::with_capacity(256);
    out.extend_from_slice(format!("HTTP/1.1 {} {}\r\n", status, reason_phrase(status)).as_bytes());
    if !headers.contains("server") {
        headers.set(
            "Server",
            format!("Formularly/{}", formularly_core::PRODUCT_VERSION),
        );
    }
    if !headers.contains("date") {
        headers.set("Date", http_date(now_unix_i64().max(0) as u64));
    }
    if !headers.contains("cache-control") {
        let is_api = request_path.starts_with("/api/");
        headers.set("Cache-Control", if is_api { "no-store" } else { "no-cache" });
    }
    if !headers.contains("x-content-type-options") && request_path.starts_with("/api/") {
        headers.set("X-Content-Type-Options", "nosniff");
    }
    let no_body_status = status == 204 || status == 304 || (100..200).contains(&status);
    match &body {
        Body::Bytes(data) => {
            if !no_body_status && !headers.contains("content-length") {
                headers.set("Content-Length", data.len().to_string());
            }
        }
        Body::Empty => {
            if !no_body_status && !headers.contains("content-length") {
                headers.set("Content-Length", "0");
            }
        }
        Body::Stream(_) => {
            headers.set("Connection", "close");
            headers.remove("content-length");
        }
    }
    if !matches!(body, Body::Stream(_)) && !headers.contains("connection") {
        headers.set("Connection", if keep_alive { "keep-alive" } else { "close" });
    }
    for (name, value) in headers.iter() {
        out.extend_from_slice(name.as_bytes());
        out.extend_from_slice(b": ");
        out.extend_from_slice(value.as_bytes());
        out.extend_from_slice(b"\r\n");
    }
    out.extend_from_slice(b"\r\n");
    if is_head || no_body_status {
        return stream.write_all(&out);
    }
    match body {
        Body::Bytes(data) => {
            out.extend_from_slice(&data);
            stream.write_all(&out)?;
        }
        Body::Empty => {
            stream.write_all(&out)?;
        }
        Body::Stream(writer) => {
            stream.write_all(&out)?;
            writer(stream);
        }
    }
    stream.flush()
}

fn write_simple<W: Write>(
    stream: &mut W,
    status: u16,
    reason: &str,
    content_type: &str,
    body: &[u8],
    keep_alive: bool,
) -> io::Result<()> {
    let head = format!(
        "HTTP/1.1 {} {}\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: {}\r\n\r\n",
        status,
        reason,
        content_type,
        body.len(),
        if keep_alive { "keep-alive" } else { "close" }
    );
    stream.write_all(head.as_bytes())?;
    stream.write_all(body)?;
    stream.flush()
}

pub(crate) fn write_json_error<W: Write>(
    stream: &mut W,
    status: u16,
    code: &str,
    message: &str,
) -> io::Result<()> {
    let body = serde_json::json!({"ok": false, "code": code, "error": message}).to_string();
    write_simple(
        stream,
        status,
        reason_phrase(status),
        "application/json; charset=utf-8",
        body.as_bytes(),
        false,
    )
}

enum ChunkError {
    TooLarge,
    Malformed,
}

fn read_chunked_body<R: BufRead>(reader: &mut R, max: usize) -> Result<Vec<u8>, ChunkError> {
    let mut out = Vec::new();
    loop {
        let line = read_line_limited(reader, 1024).map_err(|_| ChunkError::Malformed)?;
        let line = line.ok_or(ChunkError::Malformed)?;
        let text = String::from_utf8_lossy(&line);
        let size_text = text.split(';').next().unwrap_or("").trim();
        let size = usize::from_str_radix(size_text, 16).map_err(|_| ChunkError::Malformed)?;
        if size == 0 {
            // Consume optional trailers until the blank line.
            loop {
                match read_line_limited(reader, 8 * 1024) {
                    Ok(Some(l)) if l == b"\r\n" || l == b"\n" => break,
                    Ok(Some(_)) => continue,
                    _ => break,
                }
            }
            break;
        }
        if out.len().saturating_add(size) > max {
            return Err(ChunkError::TooLarge);
        }
        let mut chunk = vec![0u8; size];
        reader.read_exact(&mut chunk).map_err(|_| ChunkError::Malformed)?;
        out.extend_from_slice(&chunk);
        let mut crlf = [0u8; 2];
        reader.read_exact(&mut crlf).map_err(|_| ChunkError::Malformed)?;
    }
    Ok(out)
}

fn read_line_limited<R: BufRead>(reader: &mut R, limit: usize) -> io::Result<Option<Vec<u8>>> {
    let mut out: Vec<u8> = Vec::new();
    loop {
        let (found, used) = {
            let buf = reader.fill_buf()?;
            if buf.is_empty() {
                return Ok(if out.is_empty() { None } else { Some(out) });
            }
            match buf.iter().position(|&b| b == b'\n') {
                Some(index) => {
                    out.extend_from_slice(&buf[..=index]);
                    (true, index + 1)
                }
                None => {
                    out.extend_from_slice(buf);
                    (false, buf.len())
                }
            }
        };
        reader.consume(used);
        if out.len() > limit {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "line too long"));
        }
        if found {
            return Ok(Some(out));
        }
    }
}

/// A small HTTP/1.1 client used by the tests and the instance forwarding
/// path. It connects to a loopback address, sends one request and reads the
/// complete response.
pub struct ClientResponse {
    pub status: u16,
    pub headers: Headers,
    pub body: Vec<u8>,
}

impl ClientResponse {
    pub fn json(&self) -> Option<Value> {
        serde_json::from_slice(&self.body).ok()
    }
}

pub fn http_request(
    addr: &str,
    method: &str,
    target: &str,
    headers: &[(&str, &str)],
    body: Option<&[u8]>,
    timeout: Duration,
) -> io::Result<ClientResponse> {
    let stream = TcpStream::connect_timeout(
        &addr
            .parse()
            .map_err(|e| io::Error::new(io::ErrorKind::InvalidInput, format!("{e}")))?,
        timeout,
    )?;
    stream.set_read_timeout(Some(timeout))?;
    stream.set_write_timeout(Some(timeout))?;
    let mut reader = BufReader::new(stream);
    let mut request = format!("{method} {target} HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n");
    let mut has_content_type = false;
    for (name, value) in headers {
        if name.eq_ignore_ascii_case("content-type") {
            has_content_type = true;
        }
        request.push_str(&format!("{name}: {value}\r\n"));
    }
    if let Some(data) = body {
        if !has_content_type {
            request.push_str("Content-Type: application/json\r\n");
        }
        request.push_str(&format!("Content-Length: {}\r\n", data.len()));
    }
    request.push_str("\r\n");
    reader.get_mut().write_all(request.as_bytes())?;
    if let Some(data) = body {
        reader.get_mut().write_all(data)?;
    }
    reader.get_mut().flush()?;
    let status_line = read_line_limited(&mut reader, MAX_HEADER_BYTES)?
        .ok_or_else(|| io::Error::new(io::ErrorKind::UnexpectedEof, "empty response"))?;
    let status_text = String::from_utf8_lossy(&status_line);
    let mut parts = status_text.split_whitespace();
    let _version = parts.next();
    let status: u16 = parts
        .next()
        .and_then(|s| s.parse().ok())
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "bad status line"))?;
    let mut response_headers = Headers::new();
    loop {
        let line = read_line_limited(&mut reader, MAX_HEADER_BYTES)?
            .ok_or_else(|| io::Error::new(io::ErrorKind::UnexpectedEof, "truncated headers"))?;
        let text = String::from_utf8_lossy(&line);
        let trimmed = text.trim_end_matches(['\r', '\n']);
        if trimmed.is_empty() {
            break;
        }
        if let Some((name, value)) = trimmed.split_once(':') {
            response_headers.append(name.trim(), value.trim());
        }
    }
    let mut body = Vec::new();
    if method == "HEAD" {
        // No body follows a HEAD response.
    } else if let Some(length) = response_headers
        .get("content-length")
        .and_then(|v| v.parse::<usize>().ok())
    {
        body.resize(length, 0);
        reader.read_exact(&mut body)?;
    } else if response_headers
        .get("transfer-encoding")
        .map(|v| v.to_ascii_lowercase().contains("chunked"))
        .unwrap_or(false)
    {
        body = read_chunked_body(&mut reader, DEFAULT_MAX_BODY_BYTES).map_err(|_| {
            io::Error::new(io::ErrorKind::InvalidData, "malformed chunked response")
        })?;
    } else if method != "HEAD" {
        reader.read_to_end(&mut body)?;
    }
    Ok(ClientResponse {
        status,
        headers: response_headers,
        body,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn headers_are_case_insensitive() {
        let mut headers = Headers::new();
        headers.set("Content-Type", "text/plain");
        headers.append("Set-Cookie", "a=1");
        headers.append("set-cookie", "b=2");
        assert_eq!(headers.get("content-type"), Some("text/plain"));
        assert_eq!(headers.get_all("SET-COOKIE"), vec!["a=1", "b=2"]);
        headers.set("content-type", "application/json");
        assert_eq!(headers.get("Content-Type"), Some("application/json"));
        headers.remove("Content-Type");
        assert!(!headers.contains("content-type"));
    }

    #[test]
    fn request_target_splits_query() {
        let req = Request::new("get", "/api/health?x=1&y=2");
        assert_eq!(req.method, "GET");
        assert_eq!(req.path, "/api/health");
        assert_eq!(req.query, "x=1&y=2");
        assert_eq!(req.query_get("y").as_deref(), Some("2"));
    }

    #[test]
    fn reasons_cover_common_statuses() {
        assert_eq!(reason_phrase(200), "OK");
        assert_eq!(reason_phrase(304), "Not Modified");
        assert_eq!(reason_phrase(404), "Not Found");
    }
}
