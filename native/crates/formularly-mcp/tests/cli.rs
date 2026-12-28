//! Command line front end of the MCP server binary.

use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_formularly-mcp")
}

#[test]
fn version_flag() {
    let out = Command::new(bin()).arg("--version").output().unwrap();
    assert!(out.status.success());
    let text = String::from_utf8(out.stdout).unwrap();
    assert_eq!(text.trim(), format!("formularly-mcp {}", formularly_core::PRODUCT_VERSION));
}

#[test]
fn help_flag() {
    let out = Command::new(bin()).arg("--help").output().unwrap();
    assert!(out.status.success());
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(text.contains("USAGE"));
    assert!(text.contains("--list-tools"));
    assert!(text.contains("--stdio"));
    assert!(text.contains("--http"));
}

#[test]
fn list_tools_outputs_43_json_definitions() {
    let out = Command::new(bin()).arg("--list-tools").output().unwrap();
    assert!(out.status.success());
    let tools: Value = serde_json::from_slice(&out.stdout).unwrap();
    let list = tools.as_array().unwrap();
    assert_eq!(list.len(), 43);
    assert_eq!(list[0]["name"], "solve_equation");
    assert_eq!(list[42]["name"], "equilibrium");
}

#[test]
fn call_runs_one_tool_and_sets_exit_code() {
    let out = Command::new(bin())
        .args(["--call", "calculate", r#"{"expression":"1+1"}"#])
        .output()
        .unwrap();
    assert!(out.status.success());
    let value: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(value["ok"], true);
    assert_eq!(value["result"], "2");

    let out = Command::new(bin())
        .args(["--call", "molar_mass", r#"{"formula":"Qq2"}"#])
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(1));
    let value: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(value["ok"], false);
    assert_eq!(value["error"]["code"], "unknown_element");

    let out = Command::new(bin()).args(["--call", "calculate", "not json"]).output().unwrap();
    assert_eq!(out.status.code(), Some(2));
}

#[test]
fn unknown_option_is_rejected() {
    let out = Command::new(bin()).arg("--nope").output().unwrap();
    assert_eq!(out.status.code(), Some(2));
}

#[test]
fn stdio_session_end_to_end() {
    let mut child = Command::new(bin())
        .arg("--stdio")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    {
        let stdin = child.stdin.as_mut().unwrap();
        let messages = [
            r#"{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}"#,
            r#"{"jsonrpc":"2.0","method":"notifications/initialized"}"#,
            r#"{"jsonrpc":"2.0","id":2,"method":"tools/list"}"#,
            r#"{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"convert_units","arguments":{"query":"1 km to m"}}}"#,
        ];
        for m in messages {
            writeln!(stdin, "{m}").unwrap();
        }
        stdin.flush().unwrap();
    }
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success(), "stderr: {}", String::from_utf8_lossy(&output.stderr));
    let reader = BufReader::new(output.stdout.as_slice());
    let lines: Vec<String> = reader.lines().map(|l| l.unwrap()).filter(|l| !l.trim().is_empty()).collect();
    assert_eq!(lines.len(), 3);
    let init: Value = serde_json::from_str(&lines[0]).unwrap();
    assert_eq!(init["result"]["serverInfo"]["name"], "formularly-mcp");
    assert_eq!(init["result"]["protocolVersion"], "2025-06-18");
    let list: Value = serde_json::from_str(&lines[1]).unwrap();
    assert_eq!(list["result"]["tools"].as_array().unwrap().len(), 43);
    let call: Value = serde_json::from_str(&lines[2]).unwrap();
    assert_eq!(call["result"]["structuredContent"]["result"], 1000.0);
}

#[test]
fn http_mode_reports_health() {
    // Pick a free port by binding then releasing it.
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    drop(listener);
    let mut child = Command::new(bin())
        .args(["--http", "--host", "127.0.0.1", "--port", &port.to_string(), "--quiet"])
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    // A freshly built program can take several seconds to start on a busy
    // build machine (seen on the macOS Intel runner), so wait up to 20 s and
    // keep asking until the server answers healthy.
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(20);
    let mut ok = false;
    let mut last = String::from("no attempt");
    while std::time::Instant::now() < deadline {
        if let Ok(Some(status)) = child.try_wait() {
            last = format!("the server stopped early ({status})");
            break;
        }
        match std::net::TcpStream::connect(("127.0.0.1", port)) {
            Ok(mut stream) => {
                stream.set_read_timeout(Some(std::time::Duration::from_secs(5))).unwrap();
                let request = format!(
                    "GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nConnection: close\r\n\r\n"
                );
                let mut response = String::new();
                use std::io::Read;
                match stream.write_all(request.as_bytes()).and_then(|_| stream.read_to_string(&mut response)) {
                    Ok(_) if response.contains("\"ok\":true") && response.contains("\"tools\":43") => {
                        ok = true;
                        break;
                    }
                    Ok(_) => last = format!("unexpected answer: {response:?}"),
                    Err(err) => last = format!("request failed: {err}"),
                }
            }
            Err(err) => last = format!("cannot connect: {err}"),
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    let _ = child.kill();
    let stderr = child
        .wait_with_output()
        .map(|output| String::from_utf8_lossy(&output.stderr).into_owned())
        .unwrap_or_default();
    assert!(
        ok,
        "HTTP server did not report healthy within 20 s; last attempt: {last}; server messages: {stderr:?}"
    );
}
