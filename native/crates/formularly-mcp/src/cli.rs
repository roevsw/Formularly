//! Command line front end of the MCP server (`formularly mcp` / `formularly-mcp`).

use crate::engine::ToolEngine;
use crate::http::McpHttpServer;
use crate::protocol::McpServer;
use crate::stdio;
use serde_json::Value;
use std::sync::Arc;

pub const HELP: &str = "\
Formularly MCP server

USAGE:
    formularly-mcp [OPTIONS]

OPTIONS:
    --stdio            Serve newline or Content-Length framed JSON-RPC on stdin/stdout (default)
    --http             Serve JSON-RPC over HTTP (POST /mcp, GET /health, GET /tools)
    --host <ADDR>      HTTP bind address (default 127.0.0.1)
    --port <PORT>      HTTP port (default 8765)
    --list-tools       Print the 43 tool definitions as JSON and exit
    --call <TOOL> <JSON>
                       Run one tool with JSON arguments and print the result
    --quiet            Suppress HTTP request logging
    --version          Print the version and exit
    --help             Show this help

HTTP endpoints: POST /mcp (also / and /rpc), GET /health, GET /tools.
Protocol versions: 2025-06-18 (default), 2025-03-26, 2024-11-05, 2024-10-07.";

/// Run the command line with arguments (without the program name) and the
/// given engine. Returns the process exit code.
pub fn run(args: &[String], engine: Arc<dyn ToolEngine>) -> i32 {
    let mut stdio_mode = false;
    let mut http_mode = false;
    let mut host = "127.0.0.1".to_string();
    let mut port: u16 = 8765;
    let mut list_tools = false;
    let mut call: Option<(String, String)> = None;
    let mut quiet = false;
    let mut index = 0;
    while index < args.len() {
        match args[index].as_str() {
            "--stdio" => stdio_mode = true,
            "--http" => http_mode = true,
            "--host" => {
                index += 1;
                match args.get(index) {
                    Some(v) => host = v.clone(),
                    None => {
                        eprintln!("--host requires a value");
                        return 2;
                    }
                }
            }
            "--port" => {
                index += 1;
                match args.get(index).and_then(|v| v.parse::<u16>().ok()) {
                    Some(v) => port = v,
                    None => {
                        eprintln!("--port requires a number");
                        return 2;
                    }
                }
            }
            "--list-tools" => list_tools = true,
            "--call" => {
                let tool = args.get(index + 1).cloned();
                let raw = args.get(index + 2).cloned();
                match (tool, raw) {
                    (Some(t), Some(a)) => {
                        call = Some((t, a));
                        index += 2;
                    }
                    _ => {
                        eprintln!("--call requires TOOL and JSON arguments");
                        return 2;
                    }
                }
            }
            "--quiet" | "-q" => quiet = true,
            "--version" | "-V" => {
                println!("formularly-mcp {}", crate::server_version());
                return 0;
            }
            "--help" | "-h" => {
                println!("{HELP}");
                return 0;
            }
            other => {
                eprintln!("Unknown option: {other}");
                eprintln!("{HELP}");
                return 2;
            }
        }
        index += 1;
    }

    if list_tools {
        println!("{}", serde_json::to_string_pretty(&Value::Array(crate::tools::tools_list().to_vec())).unwrap_or_default());
        return 0;
    }
    if let Some((tool, raw)) = call {
        let arguments: Value = match serde_json::from_str(&raw) {
            Ok(v) => v,
            Err(err) => {
                println!("{}", serde_json::json!({"error": format!("Invalid JSON arguments: {err}")}));
                return 2;
            }
        };
        let result = crate::tools::invoke_tool(engine.as_ref(), &tool, Some(&arguments));
        println!("{}", serde_json::to_string_pretty(&result).unwrap_or_else(|_| "{}".into()));
        return if result.get("ok").and_then(Value::as_bool).unwrap_or(false) { 0 } else { 1 };
    }
    let server = Arc::new(McpServer::new(engine));
    if http_mode && !stdio_mode {
        let mut http = match McpHttpServer::bind_host(&host, port, Arc::clone(&server)) {
            Ok(h) => h,
            Err(err) => {
                eprintln!("Cannot listen on {host}:{port}: {err}");
                return 1;
            }
        };
        http.set_quiet(quiet);
        if !quiet {
            eprintln!(
                "{} {} listening on http://{}:{}/mcp ({} tools)",
                crate::SERVER_NAME,
                crate::server_version(),
                http.local_addr().ip(),
                http.local_addr().port(),
                crate::tools::tool_count()
            );
        }
        if let Err(err) = http.serve() {
            eprintln!("HTTP server error: {err}");
            return 1;
        }
        return 0;
    }
    let stdin = std::io::stdin();
    let stdout = std::io::stdout();
    match stdio::serve_stdio(&server, stdin.lock(), stdout.lock()) {
        Ok(()) => 0,
        Err(err) => {
            eprintln!("stdio error: {err}");
            1
        }
    }
}
