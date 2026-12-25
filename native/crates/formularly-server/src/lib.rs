//! Local HTTP service of the Formularly native application.
//!
//! The server exposes the web app and the Office add-ins, the JSON API the
//! application and add-ins use, document and picture export, the tool
//! catalogue and call endpoint, the signed open-link API (`/api/open/*`) and
//! the authenticated handoff API (`/api/handoff/*`) that connects an OS
//! protocol handler to a running instance.
//!
//! ```
//! use formularly_server::{ServerBuilder, ServerConfig};
//! ```
//!
//! Layout:
//!
//! * [`http`] - HTTP/1.1 parsing, keep-alive connections, streamed responses
//!   and a small client used by tests and instance forwarding.
//! * [`router`] - [`ServerState`] and request routing with pluggable
//!   [`router::RouteExtension`] route families.
//! * [`static_files`] - static app/Office/data files with ETag and
//!   `Last-Modified` revalidation and a versioned service-worker cache.
//! * [`tokens`] and [`links`] - the `fq1` signed-token format and
//!   `formularly://` links.
//! * [`open_api`] - `/api/open/*` broker: one-time tokens, pending opens and
//!   the active equation.
//! * [`handoff`] - `/api/handoff/*` registry, server-sent events and the
//!   instance state file.
//! * [`instance`] - single-instance lock, local IPC, pending store, replay
//!   guard and the fast port-in-use probe.
//! * [`settings`] - per-user configuration and opening settings.
//! * [`tools`] - the 43-tool catalogue and the [`tools::ToolHost`] trait.
//! * [`export`] - `/api/export/*` request validation and the
//!   [`export::ExportBackend`] trait.
//! * `tls` (feature `tls`) - `rcgen` certificate generation and a `rustls`
//!   listener.
//!
//! Backends are injected so the crate builds and tests without the JavaScript
//! engine, the OOXML writer or the picture renderer: implement
//! [`tools::ToolHost`] and [`export::ExportBackend`] and pass them to
//! [`ServerBuilder`].

pub mod engine_host;
pub mod export;
pub mod handoff;
pub mod http;
pub mod instance;
pub mod links;
pub mod open_api;
pub mod router;
pub mod settings;
pub mod static_files;
pub mod tokens;
pub mod tools;
pub mod util;

#[cfg(feature = "tls")]
pub mod tls;

pub use engine_host::{CompositeToolHost, EngineToolHost, FnToolHost};
pub use export::{ExportBackend, ExportError, ExportedFile, NoExportBackend};
pub use handoff::{HandoffContext, HandoffRegistry};
pub use http::{HttpHandler, Request, Response, Server, ServerHandle, ServerOptions};
pub use open_api::{OpenApi, OpenBroker, OpenRequest};
pub use router::{RouteExtension, ServerBuilder, ServerConfig, ServerState};
pub use settings::{OpenSettings, SettingsStore};
pub use static_files::StaticSite;
pub use tools::{catalogue, CatalogueHost, ToolCallOutcome, ToolHost, ToolSpec};

use std::io;
use std::net::SocketAddr;
#[cfg(feature = "tls")]
use std::path::PathBuf;
use std::sync::Arc;

/// A server that was bound, attached to its state and started on a thread.
pub struct RunningServer {
    pub handle: ServerHandle,
    pub state: Arc<ServerState>,
    pub addr: SocketAddr,
}

impl RunningServer {
    pub fn port(&self) -> u16 {
        self.addr.port()
    }

    pub fn url(&self) -> String {
        format!("http://{}:{}", self.addr.ip(), self.addr.port())
    }

    /// Stop the accept loop and remove the instance state file.
    pub fn shutdown(mut self) {
        self.state.remove_instance_state();
        self.handle.shutdown();
    }
}

impl Drop for RunningServer {
    fn drop(&mut self) {
        self.state.remove_instance_state();
    }
}

/// Bind and start a server on a background thread. The listening port is
/// available from [`RunningServer::port`] (useful with port 0).
pub fn spawn_server(builder: ServerBuilder) -> io::Result<RunningServer> {
    let state = builder.build();
    let options = ServerOptions {
        host: state.config.host.clone(),
        port: state.config.port,
        max_body_bytes: state.config.max_body_bytes,
        quiet: state.config.quiet,
    };
    let server = Server::bind(options, state.clone())?;
    let addr = server.local_addr();
    state.attach_addr(addr);
    let handle = server.spawn();
    Ok(RunningServer { handle, state, addr })
}

/// Bind a server on the current thread's process address and write the
/// handoff instance state file. Removes the state file on exit.
pub fn serve(config: ServerConfig) -> io::Result<()> {
    let enable_handoff = config.enable_handoff;
    let quiet = config.quiet;
    let state_dir = config.state_dir.clone();
    let root = config.root.clone();
    let state = ServerBuilder::new(root).config(config).build();
    let options = ServerOptions {
        host: state.config.host.clone(),
        port: state.config.port,
        max_body_bytes: state.config.max_body_bytes,
        quiet,
    };
    let server = Server::bind(options, state.clone())?;
    let addr = server.local_addr();
    state.attach_addr(addr);
    if enable_handoff {
        if let Err(err) = state.publish_instance_state(&addr.ip().to_string(), addr.port(), "http") {
            if !quiet {
                eprintln!("  Warning: instance state file not written: {}", err.message);
            }
        }
    }
    let _ = state_dir;
    let result = server.serve();
    state.remove_instance_state();
    result
}

/// Bind an HTTPS server using a certificate in `tls_dir` (generated with
/// `rcgen` when missing) and serve until interrupted.
#[cfg(feature = "tls")]
pub fn serve_tls(config: ServerConfig, tls_dir: Option<PathBuf>) -> io::Result<()> {
    let quiet = config.quiet;
    let enable_handoff = config.enable_handoff;
    let root = config.root.clone();
    let state = ServerBuilder::new(root).config(config).build();
    let cert_dir = tls_dir.unwrap_or_else(|| settings::config_dir(true).join("tls"));
    let paths = tls::ensure_certificate(&cert_dir)
        .map_err(|err| io::Error::new(io::ErrorKind::Other, err.to_string()))?;
    let (cert_pem, key_pem) = tls::load_cert_pair(&paths.cert, &paths.key)
        .map_err(|err| io::Error::new(io::ErrorKind::Other, err.to_string()))?;
    let options = ServerOptions {
        host: state.config.host.clone(),
        port: state.config.port,
        max_body_bytes: state.config.max_body_bytes,
        quiet,
    };
    let server = tls::TlsServer::bind(options, state.clone(), &cert_pem, &key_pem)
        .map_err(|err| io::Error::new(io::ErrorKind::Other, err.to_string()))?;
    let addr = server.local_addr();
    state.attach_addr(addr);
    if enable_handoff {
        let _ = state.publish_instance_state(&addr.ip().to_string(), addr.port(), "https");
    }
    let result = server.serve();
    state.remove_instance_state();
    result
}

#[cfg(test)]
mod tests {
    #[test]
    fn product_version_is_the_product_version() {
        assert_eq!(formularly_core::PRODUCT_VERSION, "0.4.1.0");
        assert_eq!(formularly_core::VERSION, "0.4.1");
    }
}
