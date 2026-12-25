//! Shared fixtures for the integration tests: a temporary resource tree, mock
//! tool and export backends and a small HTTP client.

#![allow(dead_code)]

use formularly_server::export::{content_type_for, ExportBackend, ExportError, ExportedFile};
use formularly_server::http::{http_request, ClientResponse};
use formularly_server::tools::{ToolCallOutcome, ToolHost};
use formularly_server::{ServerBuilder, ServerConfig, ServerState};
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

pub struct TestEnv {
    pub base: PathBuf,
    pub root: PathBuf,
    pub config_dir: PathBuf,
    pub runtime_dir: PathBuf,
}

impl TestEnv {
    pub fn new(tag: &str) -> TestEnv {
        let base = std::env::temp_dir().join(format!(
            "formularly-it-{tag}-{}",
            formularly_server::util::random_hex_id(6)
        ));
        let root = base.join("root");
        let config_dir = base.join("config");
        let runtime_dir = base.join("runtime");
        std::fs::create_dir_all(root.join("app/js")).unwrap();
        std::fs::create_dir_all(root.join("app/styles")).unwrap();
        std::fs::create_dir_all(root.join("app/data")).unwrap();
        std::fs::create_dir_all(root.join("office/shared")).unwrap();
        std::fs::create_dir_all(root.join("data/presets")).unwrap();
        std::fs::create_dir_all(&config_dir).unwrap();
        std::fs::create_dir_all(&runtime_dir).unwrap();
        std::fs::write(
            root.join("app/index.html"),
            "<!doctype html><html><head><title>Formularly</title></head><body>app</body></html>",
        )
        .unwrap();
        std::fs::write(
            root.join("app/sw.js"),
            "/* Service worker */\nconst CACHE = 'formularly-v0.2.0.0';\nconst CORE = ['./', './index.html'];\n",
        )
        .unwrap();
        std::fs::write(root.join("app/js/app.js"), "export const version = '0.4.1.0';\n").unwrap();
        std::fs::write(root.join("app/styles/main.css"), "body { margin: 0; }\n").unwrap();
        std::fs::write(root.join("app/data/presets.json"), "{\"presets\": []}\n").unwrap();
        std::fs::write(
            root.join("office/shared/word-addin.js"),
            "window.FormularlyWordAddin = {};\n",
        )
        .unwrap();
        std::fs::write(root.join("data/presets/quadratic.eqp"), "x^2=0\n").unwrap();
        std::fs::write(root.join("data/presets/linear.eqp"), "x=0\n").unwrap();
        TestEnv {
            base,
            root,
            config_dir,
            runtime_dir,
        }
    }

    pub fn builder(&self) -> ServerBuilder {
        let config = ServerConfig::new(&self.root);
        ServerBuilder::new(&self.root)
            .config(config)
            .port(0)
            .quiet(true)
            .config_dir(&self.config_dir)
            .runtime_dir(&self.runtime_dir)
    }

    pub fn default_state(&self) -> Arc<ServerState> {
        self.builder()
            .tools(Arc::new(MockTools))
            .exporter(Arc::new(MockExport))
            .build()
    }

    pub fn cleanup(&self) {
        for _ in 0..40 {
            match std::fs::remove_dir_all(&self.base) {
                Ok(()) => return,
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => return,
                Err(_) => std::thread::sleep(Duration::from_millis(50)),
            }
        }
        let _ = std::fs::remove_dir_all(&self.base);
    }
}

impl Drop for TestEnv {
    fn drop(&mut self) {
        self.cleanup();
    }
}

/// A deterministic tool host for tests. Results echo the arguments so the
/// tests check the actual content and not only `ok: true`.
pub struct MockTools;

impl ToolHost for MockTools {
    fn call_tool(&self, name: &str, arguments: &Value) -> ToolCallOutcome {
        match name {
            "render_equation" => {
                let latex = arguments.get("latex").and_then(|v| v.as_str()).unwrap_or("");
                let color = arguments.get("color").and_then(|v| v.as_str()).unwrap_or("#111827");
                ToolCallOutcome::from_result(
                    name,
                    json!({
                        "ok": true,
                        "tool": name,
                        "svg": format!("<svg data-latex=\"{latex}\" data-color=\"{color}\"></svg>"),
                        "width": 120,
                        "height": 32
                    }),
                )
            }
            "solve_equation" => {
                let equation = arguments.get("equation").and_then(|v| v.as_str()).unwrap_or("");
                ToolCallOutcome::from_result(
                    name,
                    json!({
                        "ok": true,
                        "tool": name,
                        "equation": equation,
                        "solutions": ["x = 2", "x = 3"],
                        "latex": "x \\in \\{2, 3\\}"
                    }),
                )
            }
            "check_equation" => ToolCallOutcome::from_result(
                name,
                json!({"ok": false, "tool": name, "error": "Could not parse equation", "error_code": "parse_error"}),
            ),
            other => ToolCallOutcome::failure(other, "unknown_tool", format!("Unknown tool '{other}'")),
        }
    }
}

/// A deterministic export backend: document exports echo the title and the
/// equation count, image exports echo the LaTeX, font size and colour.
pub struct MockExport;

impl ExportBackend for MockExport {
    fn export_document(
        &self,
        request: &formularly_server::export::DocumentExportRequest,
    ) -> Result<ExportedFile, ExportError> {
        let body = format!(
            "{}|{}|{}|{}",
            request.format,
            request.title,
            request.equations.len(),
            request.equations[0].latex.clone().unwrap_or_default()
        );
        let mut file = ExportedFile::new(body.into_bytes(), content_type_for(&request.format));
        file.validation = Some(json!({
            "valid": true,
            "count": request.equations.len(),
            "numbered": request.numbered
        }));
        Ok(file)
    }

    fn export_image(
        &self,
        request: &formularly_server::export::ImageExportRequest,
    ) -> Result<ExportedFile, ExportError> {
        if request.latex.as_deref() == Some("\\invalid") {
            return Err(ExportError::new(422, "render_failed", "Could not render the equation"));
        }
        let body = format!(
            "{}|{}|{}|{}",
            request.format,
            request.latex.clone().unwrap_or_default(),
            request.font_size,
            request.color
        );
        Ok(ExportedFile::new(body.into_bytes(), content_type_for(&request.format)))
    }
}

pub fn addr(port: u16) -> String {
    format!("127.0.0.1:{port}")
}

pub fn get(port: u16, target: &str) -> ClientResponse {
    http_request(
        &addr(port),
        "GET",
        target,
        &[
            ("Host", &format!("127.0.0.1:{port}")),
            ("X-Formularly-Client", "local"),
        ],
        None,
        Duration::from_secs(5),
    )
    .unwrap()
}

/// Send one request as an explicit local client (adds the internal-client
/// header every non-browser Formularly client sends). Own-page tests use
/// [`plain_request`] to send a request without it.
pub fn request(
    port: u16,
    method: &str,
    target: &str,
    headers: &[(&str, &str)],
    body: Option<&[u8]>,
) -> ClientResponse {
    let mut all: Vec<(&str, &str)> = headers.to_vec();
    if !all.iter().any(|(name, _)| name.eq_ignore_ascii_case("x-formularly-client")) {
        all.push(("X-Formularly-Client", "local"));
    }
    http_request(&addr(port), method, target, &all, body, Duration::from_secs(5)).unwrap()
}

/// Send one request exactly as given (no implicit local-client header).
pub fn plain_request(
    port: u16,
    method: &str,
    target: &str,
    headers: &[(&str, &str)],
    body: Option<&[u8]>,
) -> ClientResponse {
    http_request(&addr(port), method, target, headers, body, Duration::from_secs(5)).unwrap()
}

pub fn post_json(port: u16, target: &str, body: &Value) -> ClientResponse {
    let raw = serde_json::to_vec(body).unwrap();
    request(
        port,
        "POST",
        target,
        &[("Host", &format!("127.0.0.1:{port}")), ("Content-Type", "application/json")],
        Some(&raw),
    )
}

pub fn json(response: &ClientResponse) -> Value {
    response
        .json()
        .unwrap_or_else(|| panic!("response is not JSON: {:?}", String::from_utf8_lossy(&response.body)))
}

pub fn body_text(response: &ClientResponse) -> String {
    String::from_utf8_lossy(&response.body).into_owned()
}
