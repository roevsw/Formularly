//! HTTP transport for the MCP server.
//!
//! Endpoints follow the application's MCP HTTP contract:
//! `POST /mcp` (also `/` and `/rpc`) carries JSON-RPC, `GET /health` reports
//! liveness, `GET /tools` (also `/api/tools`) lists tool schemas. JSON-RPC
//! batches, notifications (`202 Accepted` with an empty body), CORS preflight
//! and the 2 MiB request body cap are handled here.

use crate::protocol::{error_response, McpServer, DEFAULT_PROTOCOL, SERVER_NAME};
use crate::tools;
use serde_json::{json, Value};
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream, ToSocketAddrs};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::Duration;

/// Maximum accepted HTTP request body (2 MiB).
pub const MAX_BODY: usize = 2 * 1024 * 1024;

const JSON_TYPE: &str = "application/json; charset=utf-8";

/// A complete HTTP response produced by [`handle_http_request`].
#[derive(Debug, Clone)]
pub struct HttpResponse {
    pub status: u16,
    pub content_type: String,
    pub body: Vec<u8>,
}

impl HttpResponse {
    pub fn json(status: u16, value: &Value) -> Self {
        let body = serde_json::to_vec(value).unwrap_or_else(|_| b"{}".to_vec());
        HttpResponse { status, content_type: JSON_TYPE.into(), body }
    }

    pub fn empty(status: u16) -> Self {
        HttpResponse { status, content_type: String::new(), body: Vec::new() }
    }

    pub fn text(&self) -> String {
        String::from_utf8_lossy(&self.body).into_owned()
    }
}

/// Route one HTTP request (method, path without query, raw body) to the MCP
/// handler. This is the whole HTTP surface and is transport free so it can be
/// mounted by a larger server as well.
pub fn handle_http_request(server: &McpServer, method: &str, target: &str, body: &[u8]) -> HttpResponse {
    let path = target.split('?').next().unwrap_or("/");
    let method = method.to_ascii_uppercase();
    if method == "OPTIONS" {
        return HttpResponse::empty(204);
    }
    match method.as_str() {
        "GET" | "HEAD" => match path {
            "/health" | "/healthz" => HttpResponse::json(
                200,
                &json!({
                    "ok": true,
                    "server": SERVER_NAME,
                    "version": crate::server_version(),
                    "tools": tools::tool_count(),
                    "protocol": DEFAULT_PROTOCOL,
                }),
            ),
            "/tools" | "/api/tools" => HttpResponse::json(200, &json!({"tools": tools::tools_list()})),
            "/mcp" | "/" => HttpResponse::json(
                200,
                &json!({"ok": true, "transport": "http-json-rpc", "post": "/mcp", "protocol": DEFAULT_PROTOCOL}),
            ),
            _ => HttpResponse::json(404, &json!({"error": "not_found"})),
        },
        "POST" => {
            if !matches!(path, "/mcp" | "/" | "/rpc") {
                return HttpResponse::json(404, &json!({"error": "not_found"}));
            }
            if body.len() > MAX_BODY {
                return HttpResponse::json(413, &json!({"error": "request_too_large"}));
            }
            let msg: Value = match serde_json::from_slice(body) {
                Ok(v) => v,
                Err(err) => {
                    return HttpResponse::json(200, &error_response(Value::Null, -32700, &format!("Parse error: {err}"), None));
                }
            };
            match server.handle_message(&msg) {
                None => HttpResponse::empty(202),
                Some(resp) => HttpResponse::json(200, &resp),
            }
        }
        _ => HttpResponse::json(405, &json!({"error": "method_not_allowed"})),
    }
}

/// A threaded HTTP listener around a shared [`McpServer`].
pub struct McpHttpServer {
    listener: TcpListener,
    addr: SocketAddr,
    server: Arc<McpServer>,
    running: Arc<AtomicBool>,
    quiet: bool,
}

impl McpHttpServer {
    /// Bind to `host:port` (port 0 picks a free port).
    pub fn bind(addr: impl ToSocketAddrs, server: Arc<McpServer>) -> io::Result<Self> {
        let listener = TcpListener::bind(addr)?;
        let local = listener.local_addr()?;
        listener.set_nonblocking(true)?;
        Ok(McpHttpServer {
            listener,
            addr: local,
            server,
            running: Arc::new(AtomicBool::new(true)),
            quiet: false,
        })
    }

    pub fn bind_host(host: &str, port: u16, server: Arc<McpServer>) -> io::Result<Self> {
        Self::bind((host, port), server)
    }

    pub fn local_addr(&self) -> SocketAddr {
        self.addr
    }

    pub fn port(&self) -> u16 {
        self.addr.port()
    }

    pub fn server(&self) -> &Arc<McpServer> {
        &self.server
    }

    pub fn set_quiet(&mut self, quiet: bool) {
        self.quiet = quiet;
    }

    /// Stop the accept loop.
    pub fn shutdown(&self) {
        self.running.store(false, Ordering::SeqCst);
    }

    /// Run the accept loop on the current thread until [`shutdown`](Self::shutdown).
    pub fn serve(&self) -> io::Result<()> {
        while self.running.load(Ordering::SeqCst) {
            match self.listener.accept() {
                Ok((stream, _peer)) => {
                    let server = Arc::clone(&self.server);
                    let port = self.addr.port();
                    thread::spawn(move || {
                        let _ = handle_connection(stream, &server, port);
                    });
                }
                Err(err) if err.kind() == io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(2));
                }
                Err(err) if err.kind() == io::ErrorKind::Interrupted => continue,
                Err(err) => {
                    if !self.quiet {
                        eprintln!("[mcp-http] accept failed: {err}");
                    }
                    break;
                }
            }
        }
        Ok(())
    }

    /// Serve on a background thread; the returned handle can be joined after
    /// [`shutdown`](Self::shutdown).
    pub fn spawn(self) -> thread::JoinHandle<()> {
        thread::spawn(move || {
            let _ = self.serve();
        })
    }
}

fn handle_connection(mut stream: TcpStream, server: &McpServer, port: u16) -> io::Result<()> {
    stream.set_nonblocking(false)?;
    stream.set_read_timeout(Some(Duration::from_secs(30)))?;
    let request = match read_request(&mut stream)? {
        Some(req) => req,
        None => return Ok(()),
    };
    let response = if request.too_large {
        HttpResponse::json(413, &json!({"error": "request_too_large"}))
    } else if request.bad_length {
        HttpResponse::json(400, &json!({"error": "bad_content_length"}))
    } else {
        handle_http_request_checked(
            server,
            &request.method,
            &request.target,
            &request.body,
            &request.headers,
            port,
        )
    };
    write_http_response(&mut stream, &response)
}

/// Network entry point: apply the own-page check before routing an MCP HTTP
/// request. The loopback port belongs to the main Formularly origin; foreign
/// pages and requests without same-origin browser headers (or the explicit
/// `X-Formularly-Client: local` marker) are refused with 403.
pub fn handle_http_request_checked(
    server: &McpServer,
    method: &str,
    target: &str,
    body: &[u8],
    headers: &[(String, String)],
    port: u16,
) -> HttpResponse {
    let get = |name: &str| -> Option<String> {
        headers
            .iter()
            .find(|(key, _)| key.eq_ignore_ascii_case(name))
            .map(|(_, value)| value.clone())
    };
    let host_header = get("host");
    if let Err(error) =
        formularly_core::own_page::check_request(method, "http", port, host_header.as_deref(), get, false)
    {
        return HttpResponse::json(
            error.status(),
            &json!({"ok": false, "error": error.message(), "code": error.code()}),
        );
    }
    handle_http_request(server, method, target, body)
}

struct RawRequest {
    method: String,
    target: String,
    body: Vec<u8>,
    headers: Vec<(String, String)>,
    too_large: bool,
    bad_length: bool,
}

fn read_request(stream: &mut TcpStream) -> io::Result<Option<RawRequest>> {
    let mut buffer: Vec<u8> = Vec::with_capacity(1024);
    let mut chunk = [0u8; 4096];
    let header_end;
    loop {
        if let Some(pos) = find_header_end(&buffer) {
            header_end = pos;
            break;
        }
        if buffer.len() > 64 * 1024 {
            return Ok(Some(RawRequest {
                method: String::new(),
                target: String::new(),
                body: Vec::new(),
                headers: Vec::new(),
                too_large: true,
                bad_length: false,
            }));
        }
        let n = stream.read(&mut chunk)?;
        if n == 0 {
            if buffer.is_empty() {
                return Ok(None);
            }
            return Ok(None);
        }
        buffer.extend_from_slice(&chunk[..n]);
    }
    let head = String::from_utf8_lossy(&buffer[..header_end]).to_string();
    let rest = buffer[header_end + 4..].to_vec();
    let mut lines = head.split("\r\n");
    let request_line = lines.next().unwrap_or("");
    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or("").to_string();
    let target = parts.next().unwrap_or("/").to_string();
    let mut content_length: usize = 0;
    let mut bad_length = false;
    let mut headers: Vec<(String, String)> = Vec::new();
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            let name = name.trim().to_string();
            let value = value.trim().to_string();
            if name.eq_ignore_ascii_case("content-length") {
                match value.parse::<usize>() {
                    Ok(n) => content_length = n,
                    Err(_) => bad_length = true,
                }
            }
            headers.push((name, value));
        }
    }
    if content_length > MAX_BODY {
        return Ok(Some(RawRequest { method, target, body: Vec::new(), headers, too_large: true, bad_length: false }));
    }
    let mut body = rest;
    while body.len() < content_length {
        let n = stream.read(&mut chunk)?;
        if n == 0 {
            break;
        }
        body.extend_from_slice(&chunk[..n]);
    }
    body.truncate(content_length);
    Ok(Some(RawRequest { method, target, body, headers, too_large: false, bad_length }))
}

fn find_header_end(buffer: &[u8]) -> Option<usize> {
    buffer.windows(4).position(|w| w == b"\r\n\r\n")
}

fn write_http_response(stream: &mut TcpStream, response: &HttpResponse) -> io::Result<()> {
    let reason = match response.status {
        200 => "OK",
        202 => "Accepted",
        204 => "No Content",
        400 => "Bad Request",
        404 => "Not Found",
        405 => "Method Not Allowed",
        413 => "Payload Too Large",
        _ => "OK",
    };
    let mut head = format!("HTTP/1.1 {} {}\r\n", response.status, reason);
    head.push_str(&format!("Server: {SERVER_NAME}/{}\r\n", crate::server_version()));
    if !response.content_type.is_empty() {
        head.push_str(&format!("Content-Type: {}\r\n", response.content_type));
    }
    head.push_str(&format!("Content-Length: {}\r\n", response.body.len()));
    head.push_str("Connection: close\r\n\r\n");
    stream.write_all(head.as_bytes())?;
    if !response.body.is_empty() {
        stream.write_all(&response.body)?;
    }
    stream.flush()
}
