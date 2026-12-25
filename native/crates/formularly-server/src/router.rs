//! Request routing for the local Formularly service.
//!
//! [`ServerState`] owns the settings, the open-token broker, the handoff
//! registry, the static site and the pluggable tool and export backends, and
//! turns an HTTP [`Request`] into a [`Response`]. Extra route families (the
//! equation library, OCR, voice, collaboration, object endpoints) plug in via
//! [`RouteExtension`] without changing the router.

use crate::export::{
    to_response, DocumentExportRequest, ExportBackend, ImageExportRequest, NoExportBackend,
};
use crate::handoff::{
    InstanceState, HandoffContext, HANDOFF_API_PREFIX,
};
use crate::http::{HttpHandler, Request, Response};
use crate::open_api::OpenApi;
use crate::settings::{config_dir, runtime_dir};
use crate::static_files::{service_worker_cache_name, StaticSite};
use crate::tools::{parse_call_body, CatalogueHost, ToolHost};
use crate::util::now_unix;
use serde_json::{json, Value};
use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU16, Ordering};
use std::sync::{Arc, Mutex};

/// Configuration of one server instance.
#[derive(Debug, Clone)]
pub struct ServerConfig {
    pub host: String,
    pub port: u16,
    /// Resource root containing `app/`, `office/` and `data/`.
    pub root: PathBuf,
    /// Directory for the handoff `instance.json` (defaults to the per-user
    /// runtime directory).
    pub state_dir: Option<PathBuf>,
    pub quiet: bool,
    pub max_body_bytes: usize,
    pub enable_handoff: bool,
    pub forward_to_instance: bool,
    pub instance_file: Option<PathBuf>,
    pub lock_file: Option<PathBuf>,
}

impl ServerConfig {
    pub fn new(root: impl Into<PathBuf>) -> Self {
        Self {
            host: "127.0.0.1".into(),
            port: 8000,
            root: root.into(),
            state_dir: None,
            quiet: false,
            max_body_bytes: crate::http::DEFAULT_MAX_BODY_BYTES,
            enable_handoff: true,
            forward_to_instance: true,
            instance_file: None,
            lock_file: None,
        }
    }
}

/// A route family supplied by another crate (for example the equation
/// library or OCR endpoints). Return `None` to let the default router handle
/// the request.
pub trait RouteExtension: Send + Sync {
    fn handle(&self, state: &ServerState, request: &Request) -> Option<Response>;
}

/// Builder for [`ServerState`].
pub struct ServerBuilder {
    config: ServerConfig,
    config_dir: Option<PathBuf>,
    runtime_dir: Option<PathBuf>,
    tools: Option<Arc<dyn ToolHost>>,
    exporter: Option<Arc<dyn ExportBackend>>,
    extensions: Vec<Arc<dyn RouteExtension>>,
    launcher: Option<Arc<dyn Fn(&Value) -> Result<(), String> + Send + Sync>>,
    on_open: Option<Arc<dyn Fn(&Value) + Send + Sync>>,
    sse_keepalive: Option<f64>,
}

impl ServerBuilder {
    pub fn new(root: impl Into<PathBuf>) -> Self {
        Self {
            config: ServerConfig::new(root),
            config_dir: None,
            runtime_dir: None,
            tools: None,
            exporter: None,
            extensions: Vec::new(),
            launcher: None,
            on_open: None,
            sse_keepalive: None,
        }
    }

    /// Override the keepalive interval of server-sent event streams (seconds).
    pub fn sse_keepalive(mut self, seconds: f64) -> Self {
        self.sse_keepalive = Some(seconds.max(0.01));
        self
    }

    pub fn config(mut self, config: ServerConfig) -> Self {
        self.config = config;
        self
    }

    pub fn host(mut self, host: &str) -> Self {
        self.config.host = host.to_string();
        self
    }

    pub fn port(mut self, port: u16) -> Self {
        self.config.port = port;
        self
    }

    pub fn quiet(mut self, quiet: bool) -> Self {
        self.config.quiet = quiet;
        self
    }

    /// Override the per-user configuration directory (settings and signing
    /// key).
    pub fn config_dir(mut self, dir: impl Into<PathBuf>) -> Self {
        self.config_dir = Some(dir.into());
        self
    }

    /// Override the per-user runtime directory (handoff state, pending opens,
    /// replay guard).
    pub fn runtime_dir(mut self, dir: impl Into<PathBuf>) -> Self {
        self.runtime_dir = Some(dir.into());
        self
    }

    pub fn tools(mut self, host: Arc<dyn ToolHost>) -> Self {
        self.tools = Some(host);
        self
    }

    pub fn exporter(mut self, backend: Arc<dyn ExportBackend>) -> Self {
        self.exporter = Some(backend);
        self
    }

    pub fn extension(mut self, extension: Arc<dyn RouteExtension>) -> Self {
        self.extensions.push(extension);
        self
    }

    pub fn launcher(mut self, launcher: Arc<dyn Fn(&Value) -> Result<(), String> + Send + Sync>) -> Self {
        self.launcher = Some(launcher);
        self
    }

    pub fn on_open(mut self, callback: Arc<dyn Fn(&Value) + Send + Sync>) -> Self {
        self.on_open = Some(callback);
        self
    }

    pub fn build(self) -> Arc<ServerState> {
        let config = self.config;
        let cfg_dir = self.config_dir.unwrap_or_else(|| config_dir(false));
        let run_dir = self
            .runtime_dir
            .clone()
            .unwrap_or_else(|| config.state_dir.clone().unwrap_or_else(|| runtime_dir(true)));
        let site = StaticSite::new(&config.root);
        let settings_store = crate::settings::SettingsStore::new(Some(cfg_dir.join("settings.json")));
        let mut broker = crate::open_api::OpenBroker::new(
            None,
            settings_store,
            crate::instance::ReplayGuard::new(Some(run_dir.join("consumed.json"))),
            crate::instance::PendingStore::new(Some(run_dir.join("pending.json"))),
        );
        // The signing key lives in the configuration directory chosen above.
        broker.set_key_path(cfg_dir.join("open-token.key"));
        let mut open_api = OpenApi::new(broker);
        open_api.on_open = self.on_open;
        open_api.launcher = self.launcher;
        open_api.forward_to_instance = config.forward_to_instance;
        open_api.instance_file = config.instance_file.clone();
        open_api.lock_file = config.lock_file.clone();
        let mut handoff = HandoffContext::new(&config.host, config.port, "http");
        if let Some(keepalive) = self.sse_keepalive {
            handoff.sse_keepalive = keepalive;
        }
        Arc::new(ServerState {
            site,
            open_api,
            handoff,
            tools: self.tools.unwrap_or_else(|| Arc::new(CatalogueHost)),
            exporter: self.exporter.unwrap_or_else(|| Arc::new(NoExportBackend)),
            extensions: self.extensions,
            config,
            state_dir: Some(run_dir),
            started_at: now_unix(),
            bound_port: AtomicU16::new(0),
            instance_state: Mutex::new(None),
        })
    }
}

/// Shared state of a running server.
pub struct ServerState {
    pub config: ServerConfig,
    pub site: StaticSite,
    pub open_api: OpenApi,
    pub handoff: HandoffContext,
    pub tools: Arc<dyn ToolHost>,
    pub exporter: Arc<dyn ExportBackend>,
    pub extensions: Vec<Arc<dyn RouteExtension>>,
    /// Directory for the handoff instance state file (None = per-user default).
    pub state_dir: Option<PathBuf>,
    pub started_at: f64,
    pub bound_port: AtomicU16,
    instance_state: Mutex<Option<InstanceState>>,
}

impl ServerState {
    /// Record the bound address (needed when binding port 0) and return it.
    pub fn attach_addr(&self, addr: SocketAddr) -> u16 {
        self.handoff.set_port(addr.port());
        self.bound_port.store(addr.port(), Ordering::SeqCst);
        addr.port()
    }

    pub fn bound_port(&self) -> u16 {
        let port = self.bound_port.load(Ordering::SeqCst);
        if port != 0 {
            port
        } else {
            self.config.port
        }
    }

    /// Write the handoff instance state file (`instance.json`) for a running
    /// server.
    pub fn publish_instance_state(&self, host: &str, port: u16, scheme: &str) -> Result<InstanceState, crate::handoff::HandoffError> {
        let state = crate::handoff::write_instance_state(
            &self.handoff.instance_id,
            host,
            port,
            scheme,
            &self.handoff.token,
            self.handoff.started_at,
            self.state_dir.as_deref(),
        )?;
        *self.instance_state.lock().unwrap() = Some(state.clone());
        Ok(state)
    }

    /// Remove the instance state file if it still belongs to this run.
    pub fn remove_instance_state(&self) {
        if let Some(state) = self.instance_state.lock().unwrap().take() {
            crate::handoff::remove_instance_state(&state, self.state_dir.as_deref());
        }
    }

    pub fn health_value(&self) -> Value {
        let tools = self.tools.list_tools();
        let mut capabilities = json!({
            "tdl": true,
            "sympy": false,
            "lxml": false,
            "cairo": false,
            "png": true,
            "png_backend": "resvg",
            "js": false,
            "voice": {"available": false, "providers": []},
        });
        if let Some(map) = capabilities.as_object_mut() {
            if let Some(export_caps) = self.exporter.capabilities().as_object() {
                for (k, v) in export_caps {
                    map.insert(k.clone(), v.clone());
                }
            }
        }
        json!({
            "ok": true,
            "name": "Formularly",
            "version": formularly_core::PRODUCT_VERSION,
            "productVersion": formularly_core::PRODUCT_VERSION,
            "semver": formularly_core::VERSION,
            "tools": tools.len(),
            "mcp": {"name": "formularly", "version": formularly_core::PRODUCT_VERSION},
            "serviceWorkerCache": service_worker_cache_name(),
            "capabilities": capabilities,
        })
    }

    fn version_value(&self) -> Value {
        json!({
            "ok": true,
            "name": "Formularly",
            "version": formularly_core::PRODUCT_VERSION,
            "productVersion": formularly_core::PRODUCT_VERSION,
            "semver": formularly_core::VERSION,
            "serviceWorkerCache": service_worker_cache_name(),
        })
    }

    fn handle_health(&self) -> Response {
        let mut response = Response::json(200, &self.health_value());
        response.headers.set("Cache-Control", "no-store");
        response.headers.set("X-Content-Type-Options", "nosniff");
        response
    }

    fn handle_tools_list(&self) -> Response {
        let tools: Vec<Value> = self.tools.list_tools().iter().map(|t| t.to_value()).collect();
        let mut response = Response::json(200, &json!({"ok": true, "tools": tools}));
        response.headers.set("Cache-Control", "no-store");
        response.headers.set("X-Content-Type-Options", "nosniff");
        response
    }

    fn handle_tools_call(&self, request: &Request) -> Response {
        let body = match request.json_body() {
            Ok(value) => value,
            Err(message) => return error_json(400, "invalid_json", &message),
        };
        let (name, arguments) = match parse_call_body(&body) {
            Ok(pair) => pair,
            Err((message, code)) => return error_json(400, code, &message),
        };
        let outcome = self.tools.call_tool(&name, &arguments);
        let mut response = Response::json(200, &outcome.to_http_json());
        response.headers.set("Cache-Control", "no-store");
        response.headers.set("X-Content-Type-Options", "nosniff");
        response
    }

    fn handle_export_document(&self, format: &str, request: &Request) -> Response {
        let body = match request.json_body() {
            Ok(value) => value,
            Err(message) => return error_json(400, "invalid_json", &message),
        };
        let parsed = match DocumentExportRequest::parse(format, &body) {
            Ok(parsed) => parsed,
            Err(err) => return error_json(err.status, &err.code, &err.message),
        };
        match self.exporter.export_document(&parsed) {
            Ok(file) => to_response(file, format, &parsed.title),
            Err(err) => error_json(err.status, &err.code, &err.message),
        }
    }

    fn handle_export_image(&self, format: &str, request: &Request) -> Response {
        let body = match request.json_body() {
            Ok(value) => value,
            Err(message) => return error_json(400, "invalid_json", &message),
        };
        let parsed = match ImageExportRequest::parse(format, &body) {
            Ok(parsed) => parsed,
            Err(err) => return error_json(err.status, &err.code, &err.message),
        };
        match self.exporter.export_image(&parsed) {
            Ok(file) => to_response(file, format, &parsed.title),
            Err(err) => error_json(err.status, &err.code, &err.message),
        }
    }

    /// Route one request. Never panics: unexpected conditions become JSON
    /// errors so the connection thread stays alive.
    pub fn dispatch(&self, request: &Request) -> Response {
        let path = request.decoded_path();
        let method = request.method.as_str();

        // Handoff API (bearer token, loopback only).
        if path.starts_with(HANDOFF_API_PREFIX) {
            if !self.config.enable_handoff {
                return error_json(404, "handoff_disabled", "The handoff API is not available on this server");
            }
            match method {
                "GET" | "HEAD" => {
                    if let Some(response) = self.handoff.handle_get(request) {
                        return response;
                    }
                }
                "POST" => {
                    if let Some(response) = self.handoff.handle_post(request) {
                        return response;
                    }
                }
                _ => return method_not_allowed("GET, POST"),
            }
            return error_json(404, "not_found", "Not found");
        }

        // Open API (`/api/open/*`) handles its own CORS and OPTIONS.
        if path.starts_with(crate::open_api::API_PREFIX) {
            return self.open_api.dispatch(request);
        }

        // Every other /api/ route that changes state or reveals data belongs
        // to Formularly's own page.
        if path.starts_with("/api/") {
            if let Err(error) = formularly_core::own_page::check_request(
                method,
                &self.handoff.scheme,
                self.handoff.port(),
                request.header("host"),
                |name| request.header(name).map(str::to_string),
                false,
            ) {
                return error_json(error.status(), error.code(), error.message());
            }
        }

        // Built-in API endpoints.
        match path.as_str() {
            "/api/health" | "/health" => {
                if method == "GET" || method == "HEAD" {
                    return self.handle_health();
                }
                return method_not_allowed("GET, HEAD");
            }
            "/api/version" => {
                if method == "GET" || method == "HEAD" {
                    return Response::json(200, &self.version_value());
                }
                return method_not_allowed("GET, HEAD");
            }
            "/api/tools" | "/api/tools/list" => {
                if method == "GET" || method == "HEAD" {
                    return self.handle_tools_list();
                }
                if method == "POST" && path == "/api/tools" {
                    return self.handle_tools_call(request);
                }
                return method_not_allowed("GET, HEAD");
            }
            "/api/tools/call" => {
                if method != "POST" {
                    return method_not_allowed("POST");
                }
                return self.handle_tools_call(request);
            }
            "/api/presets" => {
                if method != "GET" && method != "HEAD" {
                    return method_not_allowed("GET, HEAD");
                }
                let mut response = Response::json(200, &json!({"ok": true, "presets": self.site.list_presets()}));
                response.headers.set("Cache-Control", "no-store");
                return response;
            }
            _ => {}
        }

        if let Some(rest) = path.strip_prefix("/api/export/") {
            let format = rest.trim_matches('/');
            let supported = ["docx", "pptx", "svg", "png"];
            if !supported.contains(&format) {
                return error_json(404, "not_found", &format!("Unknown export format '{format}'"));
            }
            if method != "POST" {
                return method_not_allowed("POST");
            }
            return match format {
                "docx" | "pptx" => self.handle_export_document(format, request),
                _ => self.handle_export_image(format, request),
            };
        }

        if path.starts_with("/api/") {
            for extension in &self.extensions {
                if let Some(response) = extension.handle(self, request) {
                    return response;
                }
            }
            // Endpoints that belong to optional route families report a
            // clear "not available" answer instead of a bare 404 when no
            // extension is wired in.
            let optional = [
                ("/api/ocr", "ocr"),
                ("/api/voice/", "voice"),
                ("/api/tdl/", "tdl"),
                ("/api/collab/", "collab"),
                ("/api/library", "library"),
                ("/api/object", "object"),
            ];
            for (prefix, feature) in optional {
                if path == prefix || path.starts_with(&(prefix.to_string() + "/")) || (prefix.ends_with('/') && path.starts_with(prefix)) {
                    return error_json(
                        503,
                        "not_available",
                        &format!("The {feature} endpoint is not available in this build"),
                    )
                    .header("X-Formularly-Feature", feature);
                }
            }
            return error_json(404, "not_found", "Not found");
        }

        // Static app, Office add-ins and presets.
        if method == "GET" || method == "HEAD" {
            return self.site.serve(request);
        }
        method_not_allowed("GET, HEAD")
    }
}

impl HttpHandler for ServerState {
    fn handle(&self, request: &Request) -> Response {
        self.dispatch(request)
    }
}

/// A JSON error response with the shared envelope shape.
pub fn error_json(status: u16, code: &str, message: &str) -> Response {
    let mut response = Response::json(status, &json!({"ok": false, "error": message, "code": code}));
    response.headers.set("Cache-Control", "no-store");
    response.headers.set("X-Content-Type-Options", "nosniff");
    response
}

/// A 405 response listing the allowed methods.
pub fn method_not_allowed(allow: &str) -> Response {
    let mut response = error_json(405, "method_not_allowed", "Method not allowed");
    response.headers.set("Allow", allow);
    response
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn config_defaults() {
        let config = ServerConfig::new("/tmp/root");
        assert_eq!(config.host, "127.0.0.1");
        assert_eq!(config.port, 8000);
        assert!(config.enable_handoff);
        assert_eq!(config.max_body_bytes, crate::http::DEFAULT_MAX_BODY_BYTES);
    }
}
