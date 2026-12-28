//! Native window shell for Formularly.
//!
//! `formularly-window` hosts the Formularly web editor in the operating
//! system's web view (WebView2 on Windows, WKWebView on macOS, WebKitGTK on
//! Linux) inside ordinary resizable application windows. The crate contains
//! the JavaScript bridge protocol ([`bridge`]) and the window host event loop
//! ([`host`]); the binary is started by the Formularly command line, the
//! desktop shell and the desktop launcher.

pub mod bridge;
pub mod host;
#[cfg(target_os = "macos")]
mod menu_macos;

use formularly_core::PRODUCT_VERSION;
use formularly_window_ipc::parse_host_args;

pub const WINDOW_HOST_HELP: &str = "\
Formularly native window host.

Usage:
  formularly-window --state-dir DIR --url URL [options]

Options:
  --state-dir DIR     runtime folder holding the window host record
  --url URL           page address to load
  --action ACTION     open, open-new, focus, ping or exit (default: open)
  --title TITLE       initial window title
  --width N           initial window width in logical pixels
  --height N          initial window height in logical pixels
  --min-width N       minimum window width
  --min-height N      minimum window height
  --shutdown-on-exit  stop the local service after the last window closes
  --version           print the version and exit
  -h, --help          show this help and exit
";

/// Parse the command line and run the window host. Returns a process exit
/// code for startup failures; a running host exits through the window event
/// loop.
pub fn run_cli(args: &[String]) -> i32 {
    if args.iter().any(|arg| arg == "--version" || arg == "-V") {
        println!("Formularly {PRODUCT_VERSION}");
        return 0;
    }
    if args.iter().any(|arg| arg == "--help" || arg == "-h") {
        print!("{WINDOW_HOST_HELP}");
        return 0;
    }
    let invocation = match parse_host_args(args) {
        Ok(invocation) => invocation,
        Err(message) => {
            eprintln!("{message}");
            return 2;
        }
    };
    host::run_host(invocation)
}
