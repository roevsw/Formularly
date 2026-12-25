//! Per-user folders and the opening settings shared with the web app and the
//! Office add-ins.
//!
//! Settings live in a small JSON file in the per-user configuration directory
//! (`%APPDATA%\Formularly` on Windows, `~/Library/Application Support/Formularly`
//! on macOS, `$XDG_CONFIG_HOME/formularly` elsewhere). `FORMULARLY_CONFIG_DIR`
//! and `FORMULARLY_RUNTIME_DIR` override the locations, which keeps portable
//! installs and tests isolated from the user's real configuration.

use serde_json::{Map, Value};
use std::collections::BTreeMap;
use std::fmt;
use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

pub const APP_NAME: &str = "Formularly";
pub const APP_DIR_NAME: &str = "formularly";
pub const SETTINGS_FILE: &str = "settings.json";
pub const DEFAULT_HOST: &str = "127.0.0.1";
pub const DEFAULT_HTTP_PORT: u16 = 8000;
pub const DEFAULT_HTTPS_PORT: u16 = 8443;
pub const DEFAULT_TOKEN_TTL: u32 = 900;
pub const MIN_TOKEN_TTL: u32 = 30;
pub const MAX_TOKEN_TTL: u32 = 24 * 60 * 60;
pub const INSTANCE_FILE: &str = "desktop-instance.json";
pub const INSTANCE_LOCK_FILE: &str = "desktop-instance.lock";

pub const DEFAULT_ALLOWED_ORIGINS: [&str; 7] = [
    "http://localhost:*",
    "https://localhost:*",
    "http://127.0.0.1:*",
    "https://127.0.0.1:*",
    "http://[::1]:*",
    "https://[::1]:*",
    "null",
];

/// Environment snapshot passed to the shell (process environment by default).
pub type Env = BTreeMap<String, String>;

pub fn process_env() -> Env {
    std::env::vars().collect()
}

/// Operating system family the shell runs on.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Platform {
    Linux,
    MacOs,
    Windows,
}

impl Platform {
    pub fn current() -> Self {
        if cfg!(target_os = "windows") {
            Platform::Windows
        } else if cfg!(target_os = "macos") {
            Platform::MacOs
        } else {
            Platform::Linux
        }
    }

    pub fn parse(name: &str) -> Option<Self> {
        match name.trim().to_ascii_lowercase().as_str() {
            "linux" | "unix" | "posix" => Some(Platform::Linux),
            "macos" | "darwin" | "mac" => Some(Platform::MacOs),
            "windows" | "win32" | "nt" => Some(Platform::Windows),
            _ => None,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Platform::Linux => "linux",
            Platform::MacOs => "macos",
            Platform::Windows => "windows",
        }
    }
}

/// Opening mode stored with each open request.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum OpenMode {
    /// Editor beside the document (add-in pane or side panel).
    Panel,
    /// Separate Formularly window.
    Window,
}

impl OpenMode {
    pub fn as_str(self) -> &'static str {
        match self {
            OpenMode::Panel => "panel",
            OpenMode::Window => "window",
        }
    }

    pub fn parse(value: &str) -> Option<Self> {
        match value {
            "panel" => Some(OpenMode::Panel),
            "window" => Some(OpenMode::Window),
            _ => None,
        }
    }
}

impl fmt::Display for OpenMode {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// A settings value outside the accepted shape.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SettingsError {
    pub message: String,
    pub key: Option<String>,
}

impl SettingsError {
    pub fn new(message: impl Into<String>) -> Self {
        SettingsError { message: message.into(), key: None }
    }

    pub fn with_key(message: impl Into<String>, key: impl Into<String>) -> Self {
        SettingsError { message: message.into(), key: Some(key.into()) }
    }
}

impl fmt::Display for SettingsError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for SettingsError {}

fn env_get<'a>(env: &'a Env, key: &str) -> Option<&'a str> {
    env.get(key).map(|s| s.as_str()).filter(|s| !s.is_empty())
}

fn home_dir(env: &Env, platform: Platform) -> PathBuf {
    let candidate = match platform {
        Platform::Windows => env_get(env, "USERPROFILE").or_else(|| env_get(env, "HOME")),
        _ => env_get(env, "HOME").or_else(|| env_get(env, "USERPROFILE")),
    };
    match candidate {
        Some(value) => PathBuf::from(value),
        None => std::env::temp_dir(),
    }
}

fn expand_tilde(value: &str, env: &Env, platform: Platform) -> PathBuf {
    if value == "~" {
        return home_dir(env, platform);
    }
    if let Some(rest) = value.strip_prefix("~/").or_else(|| value.strip_prefix("~\\")) {
        return home_dir(env, platform).join(rest);
    }
    PathBuf::from(value)
}

#[cfg(unix)]
fn current_uid() -> u32 {
    unsafe extern "C" {
        fn getuid() -> u32;
    }
    unsafe { getuid() }
}

#[cfg(not(unix))]
fn current_uid() -> u32 {
    0
}

/// Per-user configuration folder.
pub fn config_dir(env: &Env, platform: Platform) -> PathBuf {
    if let Some(override_value) = env_get(env, "FORMULARLY_CONFIG_DIR") {
        return expand_tilde(override_value, env, platform);
    }
    match platform {
        Platform::Windows => {
            let base = env_get(env, "APPDATA")
                .map(PathBuf::from)
                .unwrap_or_else(|| home_dir(env, platform).join("AppData").join("Roaming"));
            base.join(APP_NAME)
        }
        Platform::MacOs => home_dir(env, platform)
            .join("Library")
            .join("Application Support")
            .join(APP_NAME),
        Platform::Linux => {
            let base = env_get(env, "XDG_CONFIG_HOME")
                .map(|v| expand_tilde(v, env, platform))
                .unwrap_or_else(|| home_dir(env, platform).join(".config"));
            base.join(APP_DIR_NAME)
        }
    }
}

/// Per-user runtime folder for the instance record, lock file and sockets.
pub fn runtime_dir(env: &Env, platform: Platform) -> PathBuf {
    if let Some(override_value) = env_get(env, "FORMULARLY_RUNTIME_DIR") {
        return expand_tilde(override_value, env, platform);
    }
    match platform {
        Platform::Windows | Platform::MacOs => config_dir(env, platform).join("run"),
        Platform::Linux => match env_get(env, "XDG_RUNTIME_DIR") {
            Some(base) => expand_tilde(base, env, platform)
                .join(format!("formularly-{}", current_uid())),
            None => config_dir(env, platform).join("run"),
        },
    }
}

/// Per-user data folder (equation library, certificates, instance state).
pub fn user_data_dir(env: &Env, platform: Platform) -> PathBuf {
    if let Some(override_value) = env_get(env, "FORMULARLY_DATA_DIR") {
        return expand_tilde(override_value, env, platform);
    }
    if let Some(home) = env_get(env, "FORMULARLY_HOME") {
        return expand_tilde(home, env, platform).join("data");
    }
    match platform {
        Platform::Windows => match env_get(env, "LOCALAPPDATA").or_else(|| env_get(env, "APPDATA")) {
            Some(base) => PathBuf::from(base).join(APP_NAME),
            None => home_dir(env, platform)
                .join("AppData")
                .join("Local")
                .join(APP_NAME),
        },
        Platform::MacOs => home_dir(env, platform)
            .join("Library")
            .join("Application Support")
            .join(APP_NAME),
        Platform::Linux => {
            let base = env_get(env, "XDG_DATA_HOME")
                .map(|v| expand_tilde(v, env, platform))
                .unwrap_or_else(|| home_dir(env, platform).join(".local").join("share"));
            base.join(APP_DIR_NAME)
        }
    }
}

/// Create a directory that only the current user can enter.
pub fn create_private_dir(path: &Path) -> io::Result<()> {
    fs::create_dir_all(path)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o700));
    }
    Ok(())
}

/// Write a file through a sibling temporary file and rename, with private
/// permissions on Unix.
pub fn atomic_write(path: &Path, text: &str, mode: u32) -> io::Result<()> {
    #[cfg(not(unix))]
    let _ = mode;
    let parent = path.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)?;
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("file");
    let tmp = parent.join(format!(".{name}.{}.tmp", std::process::id()));
    let result = (|| -> io::Result<()> {
        let mut options = fs::OpenOptions::new();
        options.write(true).create(true).truncate(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(mode);
        }
        let mut file = options.open(&tmp)?;
        file.write_all(text.as_bytes())?;
        let _ = file.sync_all();
        drop(file);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(&tmp, fs::Permissions::from_mode(mode));
        }
        fs::rename(&tmp, path)
    })();
    if result.is_err() {
        let _ = fs::remove_file(&tmp);
    }
    result
}

/// Opening behaviour shared by the desktop shell, the web app and the add-ins.
#[derive(Clone, Debug, PartialEq)]
pub struct Settings {
    pub open_mode: OpenMode,
    pub host: String,
    pub port: u16,
    pub token_ttl: u32,
    pub reuse_instance: bool,
    pub allowed_origins: Vec<String>,
    pub extra: BTreeMap<String, Value>,
}

impl Default for Settings {
    fn default() -> Self {
        Settings {
            open_mode: OpenMode::Panel,
            host: DEFAULT_HOST.to_string(),
            port: DEFAULT_HTTP_PORT,
            token_ttl: DEFAULT_TOKEN_TTL,
            reuse_instance: true,
            allowed_origins: DEFAULT_ALLOWED_ORIGINS.iter().map(|s| s.to_string()).collect(),
            extra: BTreeMap::new(),
        }
    }
}

fn lookup<'a>(data: &'a Map<String, Value>, names: &[&str]) -> Option<&'a Value> {
    for name in names {
        if let Some(value) = data.get(*name) {
            return Some(value);
        }
    }
    None
}

fn int_in_range(value: &Value, key: &str, lo: i64, hi: i64) -> Result<i64, SettingsError> {
    let number = match value {
        Value::Number(n) => n.as_i64(),
        _ => None,
    };
    let number = number.ok_or_else(|| SettingsError::with_key(format!("'{key}' must be an integer"), key))?;
    if number < lo || number > hi {
        return Err(SettingsError::with_key(
            format!("'{key}' must be between {lo} and {hi}"),
            key,
        ));
    }
    Ok(number)
}

impl Settings {
    pub fn from_value(data: &Value) -> Result<Settings, SettingsError> {
        let object = data
            .as_object()
            .ok_or_else(|| SettingsError::new("Settings must be a JSON object"))?;
        let mut settings = Settings::default();

        if let Some(raw_mode) = lookup(object, &["openMode", "open_mode"]) {
            let text = raw_mode
                .as_str()
                .ok_or_else(|| SettingsError::with_key("'openMode' must be 'panel' or 'window'", "openMode"))?;
            settings.open_mode = OpenMode::parse(text)
                .ok_or_else(|| SettingsError::with_key("'openMode' must be 'panel' or 'window'", "openMode"))?;
        }
        if let Some(raw_host) = lookup(object, &["host"]) {
            let host = raw_host
                .as_str()
                .ok_or_else(|| SettingsError::with_key("'host' must be a host name or address", "host"))?;
            let trimmed = host.trim();
            if trimmed.is_empty() || trimmed.len() > 255 || trimmed.chars().any(|c| c.is_whitespace()) {
                return Err(SettingsError::with_key("'host' must be a host name or address", "host"));
            }
            settings.host = trimmed.to_string();
        }
        if let Some(raw_port) = lookup(object, &["port"]) {
            settings.port = int_in_range(raw_port, "port", 1, 65535)? as u16;
        }
        if let Some(raw_ttl) = lookup(object, &["tokenTtl", "token_ttl"]) {
            settings.token_ttl = int_in_range(raw_ttl, "tokenTtl", MIN_TOKEN_TTL as i64, MAX_TOKEN_TTL as i64)? as u32;
        }
        if let Some(raw_reuse) = lookup(object, &["reuseInstance", "reuse_instance"]) {
            settings.reuse_instance = raw_reuse
                .as_bool()
                .ok_or_else(|| SettingsError::with_key("'reuseInstance' must be true or false", "reuseInstance"))?;
        }
        if let Some(raw_origins) = lookup(object, &["allowedOrigins", "allowed_origins"]) {
            let list = raw_origins
                .as_array()
                .ok_or_else(|| SettingsError::with_key("'allowedOrigins' must be a list of origin patterns", "allowedOrigins"))?;
            let mut origins = Vec::with_capacity(list.len());
            for item in list {
                let text = item
                    .as_str()
                    .filter(|s| !s.is_empty())
                    .ok_or_else(|| SettingsError::with_key("'allowedOrigins' must be a list of origin patterns", "allowedOrigins"))?;
                origins.push(text.to_string());
            }
            settings.allowed_origins = origins;
        }

        let known = [
            "openMode", "open_mode", "host", "port", "tokenTtl", "token_ttl",
            "reuseInstance", "reuse_instance", "allowedOrigins", "allowed_origins",
        ];
        for (key, value) in object {
            if !known.contains(&key.as_str()) {
                settings.extra.insert(key.clone(), value.clone());
            }
        }
        Ok(settings)
    }

    pub fn to_value(&self) -> Value {
        let mut object = Map::new();
        object.insert("openMode".into(), Value::String(self.open_mode.as_str().to_string()));
        object.insert("host".into(), Value::String(self.host.clone()));
        object.insert("port".into(), Value::from(self.port));
        object.insert("tokenTtl".into(), Value::from(self.token_ttl));
        object.insert("reuseInstance".into(), Value::Bool(self.reuse_instance));
        object.insert(
            "allowedOrigins".into(),
            Value::Array(self.allowed_origins.iter().map(|s| Value::String(s.clone())).collect()),
        );
        for (key, value) in &self.extra {
            object.entry(key.clone()).or_insert_with(|| value.clone());
        }
        Value::Object(object)
    }

    pub fn to_json_string(&self) -> String {
        let mut text = serde_json::to_string_pretty(&self.to_value()).unwrap_or_else(|_| "{}".to_string());
        text.push('\n');
        text
    }
}

/// Load and save [`Settings`] atomically.
#[derive(Debug, Clone)]
pub struct SettingsStore {
    pub path: PathBuf,
}

impl SettingsStore {
    pub fn new(path: impl Into<PathBuf>) -> Self {
        SettingsStore { path: path.into() }
    }

    pub fn default_in(env: &Env, platform: Platform) -> Self {
        SettingsStore::new(config_dir(env, platform).join(SETTINGS_FILE))
    }

    pub fn load(&self) -> Result<Settings, SettingsError> {
        if !self.path.exists() {
            return Ok(Settings::default());
        }
        let raw = fs::read_to_string(&self.path)
            .map_err(|e| SettingsError::new(format!("Could not read settings file: {e}")))?;
        let data: Value = serde_json::from_str(&raw)
            .map_err(|e| SettingsError::new(format!("Settings file is not valid JSON: {e}")))?;
        Settings::from_value(&data)
    }

    pub fn save(&self, settings: &Settings) -> Result<(), SettingsError> {
        atomic_write(&self.path, &settings.to_json_string(), 0o600)
            .map_err(|e| SettingsError::new(format!("Could not write settings file: {e}")))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn env(pairs: &[(&str, &str)]) -> Env {
        pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect()
    }

    #[test]
    fn config_dir_per_platform() {
        let linux = env(&[("HOME", "/home/ada")]);
        assert_eq!(config_dir(&linux, Platform::Linux), PathBuf::from("/home/ada/.config/formularly"));

        let xdg = env(&[("HOME", "/home/ada"), ("XDG_CONFIG_HOME", "/cfg")]);
        assert_eq!(config_dir(&xdg, Platform::Linux), PathBuf::from("/cfg/formularly"));

        let mac = env(&[("HOME", "/Users/ada")]);
        assert_eq!(
            config_dir(&mac, Platform::MacOs),
            PathBuf::from("/Users/ada/Library/Application Support/Formularly")
        );

        let win = env(&[("APPDATA", "C:\\Users\\ada\\AppData\\Roaming")]);
        assert_eq!(
            config_dir(&win, Platform::Windows),
            PathBuf::from("C:\\Users\\ada\\AppData\\Roaming").join("Formularly")
        );

        let override_env = env(&[("FORMULARLY_CONFIG_DIR", "/custom/cfg"), ("HOME", "/home/ada")]);
        assert_eq!(config_dir(&override_env, Platform::Linux), PathBuf::from("/custom/cfg"));
    }

    #[test]
    fn runtime_dir_per_platform_and_override() {
        let override_env = env(&[("FORMULARLY_RUNTIME_DIR", "~/run-here"), ("HOME", "/home/ada")]);
        assert_eq!(runtime_dir(&override_env, Platform::Linux), PathBuf::from("/home/ada/run-here"));

        let fallback = env(&[("HOME", "/home/ada")]);
        assert_eq!(runtime_dir(&fallback, Platform::Linux), PathBuf::from("/home/ada/.config/formularly/run"));

        let mac = env(&[("HOME", "/Users/ada")]);
        assert_eq!(
            runtime_dir(&mac, Platform::MacOs),
            PathBuf::from("/Users/ada/Library/Application Support/Formularly/run")
        );

        let win = env(&[("APPDATA", "C:\\Roaming")]);
        assert_eq!(runtime_dir(&win, Platform::Windows), PathBuf::from("C:\\Roaming").join("Formularly").join("run"));
    }

    #[test]
    fn user_data_dir_per_platform() {
        let linux = env(&[("HOME", "/home/ada")]);
        assert_eq!(user_data_dir(&linux, Platform::Linux), PathBuf::from("/home/ada/.local/share/formularly"));
        let xdg = env(&[("HOME", "/home/ada"), ("XDG_DATA_HOME", "/data")]);
        assert_eq!(user_data_dir(&xdg, Platform::Linux), PathBuf::from("/data/formularly"));
        let mac = env(&[("HOME", "/Users/ada")]);
        assert_eq!(
            user_data_dir(&mac, Platform::MacOs),
            PathBuf::from("/Users/ada/Library/Application Support/Formularly")
        );
        let win = env(&[("LOCALAPPDATA", "C:\\Local")]);
        assert_eq!(user_data_dir(&win, Platform::Windows), PathBuf::from("C:\\Local").join("Formularly"));
        let home_override = env(&[("FORMULARLY_HOME", "/opt/formularly"), ("HOME", "/home/ada")]);
        assert_eq!(user_data_dir(&home_override, Platform::Linux), PathBuf::from("/opt/formularly/data"));
        let data_override = env(&[("FORMULARLY_DATA_DIR", "/srv/data"), ("HOME", "/home/ada")]);
        assert_eq!(user_data_dir(&data_override, Platform::Linux), PathBuf::from("/srv/data"));
    }

    #[test]
    fn defaults_match_the_documented_shape() {
        let settings = Settings::default();
        assert_eq!(settings.open_mode, OpenMode::Panel);
        assert_eq!(settings.host, "127.0.0.1");
        assert_eq!(settings.port, 8000);
        assert_eq!(settings.token_ttl, 900);
        assert!(settings.reuse_instance);
        assert_eq!(settings.allowed_origins.len(), 7);
        let value = settings.to_value();
        assert_eq!(value["openMode"], json!("panel"));
        assert_eq!(value["reuseInstance"], json!(true));
    }

    #[test]
    fn parses_camel_and_snake_case_and_keeps_unknown_keys() {
        let value = json!({
            "openMode": "window",
            "host": " localhost ",
            "port": 8123,
            "tokenTtl": 60,
            "reuseInstance": false,
            "allowedOrigins": ["http://localhost:*"],
            "theme": "dark"
        });
        let settings = Settings::from_value(&value).unwrap();
        assert_eq!(settings.open_mode, OpenMode::Window);
        assert_eq!(settings.host, "localhost");
        assert_eq!(settings.port, 8123);
        assert_eq!(settings.token_ttl, 60);
        assert!(!settings.reuse_instance);
        assert_eq!(settings.allowed_origins, vec!["http://localhost:*".to_string()]);
        assert_eq!(settings.extra.get("theme"), Some(&json!("dark")));
        let written = settings.to_value();
        assert_eq!(written["theme"], json!("dark"));

        let snake = json!({"open_mode": "panel", "token_ttl": 45, "reuse_instance": true, "allowed_origins": ["null"]});
        let parsed = Settings::from_value(&snake).unwrap();
        assert_eq!(parsed.open_mode, OpenMode::Panel);
        assert_eq!(parsed.token_ttl, 45);
        assert_eq!(parsed.allowed_origins, vec!["null".to_string()]);
    }

    #[test]
    fn rejects_invalid_values_with_specific_messages() {
        let bad_mode = Settings::from_value(&json!({"openMode": "fullscreen"})).unwrap_err();
        assert_eq!(bad_mode.message, "'openMode' must be 'panel' or 'window'");
        assert_eq!(bad_mode.key.as_deref(), Some("openMode"));

        let bad_port = Settings::from_value(&json!({"port": 0})).unwrap_err();
        assert_eq!(bad_port.message, "'port' must be between 1 and 65535");

        let bad_port_type = Settings::from_value(&json!({"port": "8000"})).unwrap_err();
        assert_eq!(bad_port_type.message, "'port' must be an integer");

        let bad_ttl = Settings::from_value(&json!({"tokenTtl": 5})).unwrap_err();
        assert!(bad_ttl.message.contains("'tokenTtl' must be between 30 and 86400"));

        let bad_reuse = Settings::from_value(&json!({"reuseInstance": "yes"})).unwrap_err();
        assert_eq!(bad_reuse.message, "'reuseInstance' must be true or false");

        let bad_origins = Settings::from_value(&json!({"allowedOrigins": ["ok", ""]})).unwrap_err();
        assert!(bad_origins.message.contains("allowedOrigins"));

        let not_object = Settings::from_value(&json!([])).unwrap_err();
        assert_eq!(not_object.message, "Settings must be a JSON object");
    }

    #[test]
    fn store_round_trip_and_missing_file_defaults() {
        let root = std::env::temp_dir().join(format!("formularly-settings-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let store = SettingsStore::new(root.join("settings.json"));
        assert_eq!(store.load().unwrap(), Settings::default());

        let mut settings = Settings::default();
        settings.open_mode = OpenMode::Window;
        settings.reuse_instance = false;
        settings.extra.insert("custom".into(), json!(42));
        store.save(&settings).unwrap();
        let text = fs::read_to_string(&store.path).unwrap();
        assert!(text.ends_with('\n'));
        assert!(text.contains("\"openMode\": \"window\""));
        assert_eq!(store.load().unwrap(), settings);
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn store_reports_broken_json() {
        let root = std::env::temp_dir().join(format!("formularly-settings-bad-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        let path = root.join("settings.json");
        fs::write(&path, "{not json").unwrap();
        let store = SettingsStore::new(&path);
        let error = store.load().unwrap_err();
        assert!(error.message.starts_with("Settings file is not valid JSON:"));
        let _ = fs::remove_dir_all(&root);
    }

    #[cfg(unix)]
    #[test]
    fn saved_settings_are_owner_only() {
        use std::os::unix::fs::PermissionsExt;
        let root = std::env::temp_dir().join(format!("formularly-settings-perm-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let store = SettingsStore::new(root.join("settings.json"));
        store.save(&Settings::default()).unwrap();
        let mode = fs::metadata(&store.path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);
        let _ = fs::remove_dir_all(&root);
    }
}
