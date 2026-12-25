//! A tiny stand-in for `formularly serve`, used by the desktop integration
//! tests. It answers `/api/health` and `/api/open/request` and runs until the
//! parent process stops it.

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::time::Duration;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut host = "127.0.0.1".to_string();
    let mut port: u16 = 8000;
    let mut index = 1;
    while index < args.len() {
        match args[index].as_str() {
            "--host" if index + 1 < args.len() => {
                host = args[index + 1].clone();
                index += 2;
            }
            "--port" if index + 1 < args.len() => {
                port = args[index + 1].parse().unwrap_or(8000);
                index += 2;
            }
            _ => index += 1,
        }
    }
    let listener = TcpListener::bind((host.as_str(), port)).expect("bind mock service");
    for stream in listener.incoming() {
        match stream {
            Ok(stream) => handle(stream),
            Err(_) => break,
        }
    }
}

fn handle(mut stream: TcpStream) {
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
    let mut buffer = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) | Err(_) => break,
            Ok(n) => buffer.extend_from_slice(&chunk[..n]),
        }
        if let Some(head_end) = buffer.windows(4).position(|window| window == b"\r\n\r\n") {
            let head = String::from_utf8_lossy(&buffer[..head_end]).to_string();
            let length = head
                .lines()
                .find_map(|line| {
                    line.to_ascii_lowercase()
                        .strip_prefix("content-length:")
                        .and_then(|value| value.trim().parse::<usize>().ok())
                })
                .unwrap_or(0);
            if buffer.len() >= head_end + 4 + length {
                break;
            }
        }
    }
    let head_end = buffer
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .unwrap_or(buffer.len());
    let head = String::from_utf8_lossy(&buffer[..head_end]).to_string();
    let mut parts = head.lines().next().unwrap_or("").split_whitespace();
    let method = parts.next().unwrap_or("");
    let path = parts.next().unwrap_or("");
    let body = if method == "POST" && path.starts_with("/api/open/request") {
        r#"{"ok":true,"token":"fq1.bW9jaw.c2ln","url":"formularly://open?token=fq1.bW9jaw.c2ln"}"#.to_string()
    } else if path.starts_with("/api/health") {
        format!(
            r#"{{"ok":true,"name":"Formularly","version":"{}"}}"#,
            formularly_core::PRODUCT_VERSION
        )
    } else {
        r#"{"ok":false,"error":"not found"}"#.to_string()
    };
    let response = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        body.len(),
        body
    );
    let _ = stream.write_all(response.as_bytes());
    let _ = stream.flush();
}
