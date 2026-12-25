//! JSON-RPC over stdio: newline-delimited messages and `Content-Length`
//! framed messages, detected per message.

use crate::protocol::{error_response, McpServer};
use serde_json::Value;
use std::io::{self, BufRead, Write};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Framing {
    Newline,
    ContentLength,
}

/// Serve messages from `reader` until end of input, writing each response to
/// `writer` with the framing of its request. Notifications produce no output.
pub fn serve_stdio<R: BufRead, W: Write>(server: &McpServer, mut reader: R, mut writer: W) -> io::Result<()> {
    loop {
        let mut line = String::new();
        let read = reader.read_line(&mut line)?;
        if read == 0 {
            break;
        }
        let raw = line.trim();
        if raw.is_empty() {
            continue;
        }
        if raw.len() >= 15 && raw[..15].eq_ignore_ascii_case("content-length:") {
            let length: usize = match raw[15..].trim().parse() {
                Ok(n) => n,
                Err(_) => {
                    let err = error_response(Value::Null, -32700, "Parse error: bad Content-Length", None);
                    write_response(&mut writer, &err, Framing::ContentLength)?;
                    continue;
                }
            };
            loop {
                let mut header = String::new();
                let n = reader.read_line(&mut header)?;
                if n == 0 || header == "\r\n" || header == "\n" {
                    break;
                }
            }
            let mut body = vec![0u8; length];
            reader.read_exact(&mut body)?;
            let text = String::from_utf8_lossy(&body).to_string();
            let response = response_for(server, &text);
            write_response(&mut writer, &response, Framing::ContentLength)?;
            continue;
        }
        let text = raw.to_string();
        let response = response_for(server, &text);
        write_response(&mut writer, &response, Framing::Newline)?;
    }
    writer.flush()
}

/// Parse one JSON message and produce its response (or a parse error).
pub fn response_for(server: &McpServer, text: &str) -> Value {
    match serde_json::from_str::<Value>(text) {
        Ok(msg) => server
            .handle_message(&msg)
            .unwrap_or(Value::Null),
        Err(err) => error_response(Value::Null, -32700, &format!("Parse error: {err}"), None),
    }
}

/// Write one response; `Value::Null` means "no response due".
pub fn write_response<W: Write>(writer: &mut W, response: &Value, framing: Framing) -> io::Result<()> {
    if response.is_null() {
        return Ok(());
    }
    let data = serde_json::to_string(response)?;
    match framing {
        Framing::ContentLength => {
            write!(writer, "Content-Length: {}\r\n\r\n", data.len())?;
            writer.write_all(data.as_bytes())?;
        }
        Framing::Newline => {
            writer.write_all(data.as_bytes())?;
            writer.write_all(b"\n")?;
        }
    }
    writer.flush()
}
