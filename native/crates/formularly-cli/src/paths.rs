//! Locating the application files (web app, Office add-ins, data) on disk.

use std::path::{Path, PathBuf};

/// Directory that holds `app/`, `office/` and `data/`.
pub fn find_root(explicit: Option<&str>) -> Option<PathBuf> {
    if let Some(dir) = explicit {
        if !dir.trim().is_empty() {
            let path = PathBuf::from(dir);
            if path.join("app").join("index.html").is_file() || path.join("index.html").is_file() {
                return Some(path);
            }
        }
    }
    for variable in ["FORMULARLY_ROOT", "FORMULARLY_APP_DIR", "FORMULARLY_RESOURCE_ROOT", "FORMULARLY_REPO_ROOT"] {
        if let Ok(value) = std::env::var(variable) {
            if !value.trim().is_empty() {
                let path = PathBuf::from(value);
                if path.join("app").join("index.html").is_file() {
                    return Some(path);
                }
            }
        }
    }
    // Beside the executable: <root>/app/index.html or <root>/share/formularly/app/index.html.
    if let Ok(exe) = std::env::current_exe() {
        let mut current = exe.parent().map(Path::to_path_buf);
        for _ in 0..5 {
            let Some(dir) = current else { break };
            for candidate in [dir.clone(), dir.join("share").join("formularly"), dir.join("lib").join("formularly"), dir.join("resources")] {
                if candidate.join("app").join("index.html").is_file() {
                    return Some(candidate);
                }
            }
            current = dir.parent().map(Path::to_path_buf);
        }
    }
    // Working directory and its ancestors.
    if let Ok(cwd) = std::env::current_dir() {
        let mut current: Option<PathBuf> = Some(cwd);
        for _ in 0..5 {
            let Some(dir) = current else { break };
            if dir.join("app").join("index.html").is_file() {
                return Some(dir);
            }
            current = dir.parent().map(Path::to_path_buf);
        }
    }
    // Source tree next to the crate.
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    if let Some(root) = manifest_dir.ancestors().nth(3) {
        if root.join("app").join("index.html").is_file() {
            return Some(root.to_path_buf());
        }
    }
    None
}

/// Application directory (`<root>/app`).
pub fn app_dir(explicit: Option<&str>) -> Option<PathBuf> {
    let root = find_root(explicit)?;
    let app = root.join("app");
    if app.join("index.html").is_file() {
        Some(app)
    } else {
        None
    }
}

/// Project directory that holds `office/`, `data/` and `examples/`.
pub fn repo_dir(explicit: Option<&str>) -> Option<PathBuf> {
    if let Some(dir) = explicit {
        let path = PathBuf::from(dir);
        if path.join("office").is_dir() || path.join("app").join("index.html").is_file() {
            return Some(path);
        }
    }
    find_root(None)
}

/// Per-user runtime directory for the instance state file.
pub fn runtime_dir(override_dir: Option<&str>) -> PathBuf {
    if let Some(dir) = override_dir {
        if !dir.trim().is_empty() {
            return PathBuf::from(dir);
        }
    }
    if let Ok(value) = std::env::var("FORMULARLY_RUNTIME_DIR") {
        if !value.trim().is_empty() {
            return PathBuf::from(value);
        }
    }
    if cfg!(windows) {
        if let Ok(local) = std::env::var("LOCALAPPDATA") {
            return PathBuf::from(local).join("Formularly").join("runtime");
        }
    } else if cfg!(target_os = "macos") {
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home)
                .join("Library")
                .join("Application Support")
                .join("Formularly")
                .join("runtime");
        }
    }
    if let Ok(runtime) = std::env::var("XDG_RUNTIME_DIR") {
        if !runtime.trim().is_empty() {
            return PathBuf::from(runtime).join("formularly");
        }
    }
    let state_home = std::env::var("XDG_STATE_HOME")
        .ok()
        .filter(|value| !value.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".local").join("state"));
    state_home.join("formularly").join("runtime")
}

/// Per-user certificate directory for the HTTPS development certificate.
///
/// The order matches the other per-user folders: `FORMULARLY_TLS_DIR` first,
/// then the `data/certificates` folder under `FORMULARLY_HOME`, then the
/// platform data folder (`%LOCALAPPDATA%\Formularly\certificates` on
/// Windows, `~/Library/Application Support/Formularly/certificates` on macOS,
/// `$XDG_DATA_HOME/formularly/certificates` or
/// `~/.local/share/formularly/certificates` elsewhere).
pub fn cert_dir() -> PathBuf {
    if let Ok(value) = std::env::var("FORMULARLY_TLS_DIR") {
        if !value.trim().is_empty() {
            return PathBuf::from(value);
        }
    }
    if let Ok(value) = std::env::var("FORMULARLY_HOME") {
        if !value.trim().is_empty() {
            return PathBuf::from(value).join("data").join("certificates");
        }
    }
    if cfg!(windows) {
        if let Ok(local) = std::env::var("LOCALAPPDATA").or_else(|_| std::env::var("APPDATA")) {
            if !local.trim().is_empty() {
                return PathBuf::from(local).join("Formularly").join("certificates");
            }
        }
    } else if cfg!(target_os = "macos") {
        if let Ok(home) = std::env::var("HOME") {
            if !home.trim().is_empty() {
                return PathBuf::from(home)
                    .join("Library")
                    .join("Application Support")
                    .join("Formularly")
                    .join("certificates");
            }
        }
    }
    let data_home = std::env::var("XDG_DATA_HOME")
        .ok()
        .filter(|value| !value.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".local").join("share"));
    data_home.join("formularly").join("certificates")
}

pub fn home_dir() -> PathBuf {
    std::env::var("HOME")
        .or_else(|_| std::env::var("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from("."))
}
