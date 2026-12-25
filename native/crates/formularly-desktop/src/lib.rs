//! Native desktop shell for Formularly.
//!
//! The shell is the entry point of the desktop application. It starts or
//! reuses the local Formularly service, hands `formularly://` links and
//! `.eqe` equation files to the running window through a single-instance
//! channel, and shows the editor in Formularly's own native window hosted by
//! the system web view. The default browser is used only when the web version
//! is requested explicitly. Everything here is plain Rust with the standard
//! library plus JSON, SHA-256, base64 and TLS; no scripting runtime is needed
//! to launch the application.
//!
//! Modules:
//!
//! * [`settings`] — per-user folders and the opening settings shared with the
//!   web app and the Office add-ins;
//! * [`links`] — strict parsing and building of `formularly://` links, web
//!   deep links, markers and equation files;
//! * [`http`] — a small HTTP/1.1 client (plain and TLS) for the local service
//!   API (`/api/health`, `/api/open/request`);
//! * [`instance`] — the single-instance lock, instance record and loopback
//!   IPC channel that forwards an open request to the window already running;
//! * [`server`] — port checks, health probing and the child process that runs
//!   `formularly serve`;
//! * [`window`] — native window launching, focus windows and explicit browser
//!   launching;
//! * [`focus`] — focus-window tool names, sizes and native-window requests;
//! * [`session`] — command line parsing and the end-to-end launch flow.

pub mod args;
pub mod focus;
pub mod http;
pub mod instance;
pub mod links;
pub mod server;
pub mod session;
pub mod settings;
pub mod signals;
pub mod window;

pub use session::{run, Context};
