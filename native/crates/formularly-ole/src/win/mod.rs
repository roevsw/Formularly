//! The out-of-process OLE local server for `Formularly.Equation`.
//!
//! On Windows the module implements the COM interfaces Word and PowerPoint
//! use for an embedded object:
//!
//! * `IClassFactory` — `CreateInstance` and `LockServer`, registered on
//!   `/Embedding` with `CoRegisterClassObject`;
//! * `IOleObject` — verbs, `DoVerb` (opens the editor), extents, user type,
//!   advise;
//! * `IDataObject` — `CF_METAFILEPICT` / `CF_ENHMETAFILE`, the
//!   `Formularly Equation Data` JSON format, `LaTeX`, `CF_UNICODETEXT`,
//!   `CF_TEXT` and the preview picture, including `SetData`;
//! * `IPersistStorage` — `InitNew`, `Load`, `Save`, `SaveCompleted`,
//!   `HandsOffStorage` over the object's streams.
//!
//! On other systems the same entry points exist as a stub that reports the
//! server as unavailable.

#[cfg(windows)]
pub mod clipboard;
#[cfg(windows)]
mod com;
#[cfg(windows)]
mod data_object;
#[cfg(windows)]
mod enums;
#[cfg(windows)]
mod factory;
#[cfg(windows)]
mod host;
#[cfg(windows)]
mod notify;
#[cfg(windows)]
mod object;
#[cfg(windows)]
mod registry;
#[cfg(windows)]
mod server;
#[cfg(windows)]
pub mod spawn;
#[cfg(windows)]
mod storage;
#[cfg(windows)]
mod view;

use crate::protocol::{classify_command_line, Invocation, OpenMode};
use crate::session::EditorHost;
#[cfg(not(windows))]
use crate::session::UnavailableHost;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

#[cfg(windows)]
pub use host::LaunchEditorHost;
#[cfg(windows)]
pub use server::{run_server, ServerShared};

/// How long the server waits for the first object before giving up.
pub const DEFAULT_ACTIVATION_TIMEOUT: Duration = Duration::from_secs(120);
/// How long an editing session may stay open.
pub const DEFAULT_EDIT_TIMEOUT: Duration = Duration::from_secs(8 * 60 * 60);
/// Polling interval while waiting for the editor result.
pub const DEFAULT_POLL_INTERVAL: Duration = Duration::from_millis(100);

/// Configuration of one server run.
pub struct ServerConfig {
    /// Editor implementation used when a verb opens an equation.
    pub editor: Arc<dyn EditorHost>,
    /// Explicit open mode; `None` reads the user's settings file.
    pub open_mode: Option<OpenMode>,
    /// Application executable; `None` uses the current process (or
    /// `FORMULARLY_EXE`).
    pub app_exe: Option<PathBuf>,
    /// Settings file; `None` uses the per-user default location.
    pub settings_path: Option<PathBuf>,
    /// Time allowed for the first object to be created after `/Embedding`.
    pub activation_timeout: Duration,
    /// Time allowed for one editing session.
    pub edit_timeout: Duration,
    /// Exit once all objects have been released (a server run for one
    /// document) or stay alive for further activations.
    pub quit_when_idle: bool,
    /// Polling interval while waiting for the editor result.
    pub poll_interval: Duration,
}

impl Default for ServerConfig {
    fn default() -> Self {
        Self {
            editor: default_editor_host(
                DEFAULT_EDIT_TIMEOUT,
                DEFAULT_POLL_INTERVAL,
            ),
            open_mode: None,
            app_exe: None,
            settings_path: None,
            activation_timeout: DEFAULT_ACTIVATION_TIMEOUT,
            edit_timeout: DEFAULT_EDIT_TIMEOUT,
            quit_when_idle: true,
            poll_interval: DEFAULT_POLL_INTERVAL,
        }
    }
}

/// Build the default editor host for this system.
pub fn default_editor_host(
    edit_timeout: Duration,
    poll_interval: Duration,
) -> Arc<dyn EditorHost> {
    #[cfg(windows)]
    {
        Arc::new(LaunchEditorHost::new(None, edit_timeout, poll_interval))
    }
    #[cfg(not(windows))]
    {
        let _ = (edit_timeout, poll_interval);
        Arc::new(UnavailableHost)
    }
}

/// True when this build contains the COM server.
pub fn supported() -> bool {
    cfg!(windows)
}

/// Run the COM local server. On systems without COM this reports that the
/// server is unavailable and returns a non-zero exit code.
#[cfg(not(windows))]
pub fn run_server(_config: ServerConfig) -> i32 {
    eprintln!("formularly: the Formularly.Equation OLE server runs on Windows.");
    1
}

/// Handle the process command line. Returns `Some(exit_code)` when the process
/// was started as the OLE server or for class registration, and `None` for a
/// normal application start.
pub fn try_run_from_command_line() -> Option<i32> {
    let args: Vec<String> = std::env::args_os()
        .skip(1)
        .map(|arg| arg.to_string_lossy().into_owned())
        .collect();
    match classify_command_line(&args) {
        Invocation::None => None,
        Invocation::PrintVersion => {
            println!("{}", formularly_core::PRODUCT_VERSION);
            Some(0)
        }
        Invocation::RegisterServer { machine } => Some(register_command(machine)),
        Invocation::UnregisterServer { machine } => Some(unregister_command(machine)),
        Invocation::Embedding { clsid } | Invocation::Automation { clsid } => {
            Some(activate(clsid.as_deref()))
        }
    }
}

/// Activate the server for one class identifier (or the default class).
pub fn activate(clsid: Option<&str>) -> i32 {
    if let Some(clsid) = clsid {
        if !crate::protocol::is_our_clsid(clsid) {
            eprintln!("formularly: this server hosts Formularly.Equation, not {clsid}");
            return 2;
        }
    }
    #[cfg(windows)]
    {
        run_server(ServerConfig::default())
    }
    #[cfg(not(windows))]
    {
        eprintln!("formularly: the Formularly.Equation OLE server runs on Windows.");
        1
    }
}

fn register_command(machine: bool) -> i32 {
    #[cfg(windows)]
    {
        let scope = if machine { crate::registry::RegistryScope::Machine } else { crate::registry::RegistryScope::User };
        match std::env::current_exe() {
            Ok(exe) => match registry::register_server(&exe.to_string_lossy(), scope) {
                Ok(count) => {
                    if machine {
                        println!(
                            "Registered Formularly.Equation for all users under HKEY_LOCAL_MACHINE ({count} values)."
                        );
                    } else {
                        println!(
                            "Registered Formularly.Equation for the current user ({count} values)."
                        );
                    }
                    0
                }
                Err(message) => {
                    eprintln!("formularly: could not register Formularly.Equation: {message}");
                    1
                }
            },
            Err(error) => {
                eprintln!("formularly: could not locate the running executable: {error}");
                1
            }
        }
    }
    #[cfg(not(windows))]
    {
        let _ = machine;
        eprintln!("formularly: class registration is handled by the Windows installer.");
        1
    }
}

fn unregister_command(machine: bool) -> i32 {
    #[cfg(windows)]
    {
        let scope = if machine { crate::registry::RegistryScope::Machine } else { crate::registry::RegistryScope::User };
        match registry::unregister_server(scope) {
            Ok(count) => {
                println!("Removed Formularly.Equation registration ({count} keys).");
                0
            }
            Err(message) => {
                eprintln!("formularly: could not remove Formularly.Equation: {message}");
                1
            }
        }
    }
    #[cfg(not(windows))]
    {
        let _ = machine;
        eprintln!("formularly: class registration is handled by the Windows installer.");
        1
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_config_is_idle_exiting_with_defaults() {
        let config = ServerConfig::default();
        assert!(config.quit_when_idle);
        assert_eq!(config.open_mode, None);
        assert!(config.app_exe.is_none());
        assert_eq!(config.activation_timeout, DEFAULT_ACTIVATION_TIMEOUT);
        assert_eq!(config.edit_timeout, DEFAULT_EDIT_TIMEOUT);
        assert_eq!(config.poll_interval, DEFAULT_POLL_INTERVAL);
        assert_eq!(supported(), cfg!(windows));
    }

    #[test]
    fn activation_rejects_a_foreign_class_identifier() {
        assert_eq!(activate(Some("{0002CE03-0000-0000-C000-000000000046}")), 2);
    }
}
