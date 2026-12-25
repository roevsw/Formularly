//! Serve the Formularly web app and local API from a resource directory.
//!
//! ```text
//! cargo run --example serve -- <resource-root> [port]
//! ```
//!
//! `<resource-root>` is the directory that contains `app/`, `office/` and
//! `data/`. Without the JavaScript and OOXML backends the tool catalogue is
//! listed and tool/export calls answer with a structured `*_unavailable`
//! error; the static app, health, open-link and handoff APIs work in full.

use formularly_server::{serve, ServerConfig};

fn main() {
    let mut args = std::env::args().skip(1);
    let root = args.next().unwrap_or_else(|| ".".to_string());
    let port: u16 = args
        .next()
        .and_then(|value| value.parse().ok())
        .unwrap_or(8000);
    let mut config = ServerConfig::new(root);
    config.port = port;
    if let Err(err) = serve(config) {
        eprintln!("formularly-server: {err}");
        std::process::exit(1);
    }
}
