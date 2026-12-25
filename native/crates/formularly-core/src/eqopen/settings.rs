//! Per-user paths for opening Formularly equations and storing settings.
//!
//! Settings live in the per-user configuration directory: `%APPDATA%\Formularly`
//! on Windows, `~/Library/Application Support/Formularly` on macOS and
//! `$XDG_CONFIG_HOME/formularly` (or `~/.config/formularly`) elsewhere.
//! `FORMULARLY_CONFIG_DIR` and `FORMULARLY_RUNTIME_DIR` override the locations.

use std::path::{Path, PathBuf};

pub const APP_NAME: &str = "Formularly";
pub const APP_DIR_NAME: &str = "formularly";
pub const SETTINGS_FILE: &str = "settings.json";
pub const OPEN_MODES: [&str; 2] = ["panel", "window"];
pub const DEFAULT_HOST: &str = "127.0.0.1";
pub const DEFAULT_PORT: u16 = 8000;
pub const DEFAULT_TTL: i64 = 900;
pub const MIN_TTL: i64 = 30;
pub const MAX_TTL: i64 = 24 * 60 * 60;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SettingsError {
    pub message: String,
    pub key: Option<String>,
}

impl SettingsError {
    pub fn new(message: impl Into<String>, key: Option<&str>) -> Self {
        Self { message: message.into(), key: key.map(|k| k.to_string()) }
    }
}

impl std::fmt::Display for SettingsError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.message)
    }
}

impl std::error::Error for SettingsError {}

fn home_dir() -> PathBuf {
    std::env::var_os("HOME")
        .or_else(|| std::env::var_os("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

fn expand_tilde(path: &str) -> PathBuf {
    if path == "~" {
        return home_dir();
    }
    if let Some(rest) = path.strip_prefix("~/") {
        return home_dir().join(rest);
    }
    PathBuf::from(path)
}

/// Per-user configuration directory.
pub fn config_dir(create: bool) -> PathBuf {
    let path = if let Some(override_dir) = std::env::var_os("FORMULARLY_CONFIG_DIR") {
        expand_tilde(&override_dir.to_string_lossy())
    } else if cfg!(windows) {
        let base = std::env::var_os("APPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| home_dir().join("AppData").join("Roaming"));
        base.join(APP_NAME)
    } else if cfg!(target_os = "macos") {
        home_dir().join("Library").join("Application Support").join(APP_NAME)
    } else {
        let base = std::env::var_os("XDG_CONFIG_HOME")
            .map(|v| expand_tilde(&v.to_string_lossy()))
            .unwrap_or_else(|| home_dir().join(".config"));
        base.join(APP_DIR_NAME)
    };
    if create {
        let _ = std::fs::create_dir_all(&path);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o700));
        }
    }
    path
}

/// Per-user runtime directory for locks, sockets and single-instance files.
pub fn runtime_dir(create: bool) -> PathBuf {
    let path = if let Some(override_dir) = std::env::var_os("FORMULARLY_RUNTIME_DIR") {
        expand_tilde(&override_dir.to_string_lossy())
    } else if cfg!(windows) {
        config_dir(false).join("run")
    } else if let Some(base) = std::env::var_os("XDG_RUNTIME_DIR") {
        let slug = format!("formularly-{}", user_id());
        expand_tilde(&base.to_string_lossy()).join(slug)
    } else {
        config_dir(false).join("run")
    };
    if create {
        if std::fs::create_dir_all(&path).is_err() {
            let fallback = config_dir(true).join("run");
            let _ = std::fs::create_dir_all(&fallback);
            return fallback;
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o700));
        }
    }
    path
}

#[cfg(unix)]
fn user_id() -> u32 {
    // /proc/self/status carries the real uid without a libc dependency.
    if let Ok(text) = std::fs::read_to_string("/proc/self/status") {
        for line in text.lines() {
            if let Some(rest) = line.strip_prefix("Uid:") {
                if let Some(first) = rest.split_whitespace().next() {
                    if let Ok(uid) = first.parse() {
                        return uid;
                    }
                }
            }
        }
    }
    0
}

#[cfg(not(unix))]
fn user_id() -> u32 {
    0
}

/// Write `text` to `path` through a sibling temporary file and rename.
pub fn atomic_write_text(path: &Path, text: &str) -> std::io::Result<()> {
    atomic_write_bytes(path, text.as_bytes())
}

/// Write `data` to `path` through a sibling temporary file and rename.
pub fn atomic_write_bytes(path: &Path, data: &[u8]) -> std::io::Result<()> {
    use std::io::Write;
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let name = path
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| "file".to_string());
    let tmp = path.with_file_name(format!(".{}.{}.tmp", name, std::process::id()));
    {
        let mut options = std::fs::OpenOptions::new();
        options.write(true).create(true).truncate(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let mut file = options.open(&tmp)?;
        file.write_all(data)?;
        file.flush()?;
    }
    match std::fs::rename(&tmp, path) {
        Ok(()) => Ok(()),
        Err(err) => {
            let _ = std::fs::remove_file(&tmp);
            Err(err)
        }
    }
}
