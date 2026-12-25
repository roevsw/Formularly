//! Per-user directories and opening settings for the local service.
//!
//! Settings live in `settings.json` in the per-user configuration directory
//! (`%APPDATA%\Formularly` on Windows, `~/Library/Application Support/Formularly`
//! on macOS, `$XDG_CONFIG_HOME/formularly` elsewhere). `FORMULARLY_CONFIG_DIR`
//! and `FORMULARLY_RUNTIME_DIR` override the locations, which keeps portable
//! installs and tests isolated from the user's real configuration.

use crate::util::{atomic_write, env_path};
use serde_json::{Map, Value};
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
pub const DEFAULT_ALLOWED_ORIGINS: [&str; 7] = [
    "http://localhost:*",
    "https://localhost:*",
    "http://127.0.0.1:*",
    "https://127.0.0.1:*",
    "http://[::1]:*",
    "https://[::1]:*",
    "null",
];

/// An invalid settings value; `key` names the offending field.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SettingsError {
    pub message: String,
    pub key: Option<String>,
}

impl SettingsError {
    pub fn new(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
            key: None,
        }
    }

    pub fn with_key(message: impl Into<String>, key: &str) -> Self {
        Self {
            message: message.into(),
            key: Some(key.to_string()),
        }
    }
}

impl std::fmt::Display for SettingsError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for SettingsError {}

#[cfg(unix)]
fn current_uid() -> u32 {
    extern "C" {
        fn getuid() -> u32;
    }
    unsafe { getuid() }
}

#[cfg(not(unix))]
fn current_uid() -> u32 {
    0
}

#[cfg(target_os = "macos")]
fn is_macos() -> bool {
    true
}

#[cfg(not(target_os = "macos"))]
fn is_macos() -> bool {
    false
}

fn home_dir() -> PathBuf {
    env_path("HOME")
        .or_else(|| env_path("USERPROFILE"))
        .unwrap_or_else(|| PathBuf::from("."))
}

/// Per-user configuration directory.
pub fn config_dir(create: bool) -> PathBuf {
    let path = if let Some(override_dir) = env_path("FORMULARLY_CONFIG_DIR") {
        override_dir
    } else if cfg!(windows) {
        env_path("APPDATA")
            .unwrap_or_else(|| home_dir().join("AppData").join("Roaming"))
            .join(APP_NAME)
    } else if is_macos() {
        home_dir()
            .join("Library")
            .join("Application Support")
            .join(APP_NAME)
    } else {
        env_path("XDG_CONFIG_HOME")
            .unwrap_or_else(|| home_dir().join(".config"))
            .join(APP_DIR_NAME)
    };
    if create {
        let _ = std::fs::create_dir_all(&path);
        crate::util::restrict_permissions(&path, 0o700);
    }
    path
}

/// Per-user runtime directory for instance state, locks and pending opens.
pub fn runtime_dir(create: bool) -> PathBuf {
    let path = if let Some(override_dir) = env_path("FORMULARLY_RUNTIME_DIR") {
        override_dir
    } else if cfg!(windows) {
        config_dir(false).join("run")
    } else if let Some(xdg) = env_path("XDG_RUNTIME_DIR") {
        xdg.join(format!("formularly-{}", current_uid()))
    } else {
        config_dir(false).join("run")
    };
    if create {
        if std::fs::create_dir_all(&path).is_err() {
            let fallback = config_dir(true).join("run");
            let _ = std::fs::create_dir_all(&fallback);
            return fallback;
        }
        crate::util::restrict_permissions(&path, 0o700);
    }
    path
}

/// User-chosen opening behaviour shared by the desktop app and add-ins.
#[derive(Debug, Clone, PartialEq)]
pub struct OpenSettings {
    pub open_mode: String,
    pub host: String,
    pub port: u16,
    pub token_ttl: i64,
    pub reuse_instance: bool,
    pub allowed_origins: Vec<String>,
    pub extra: Map<String, Value>,
}

impl Default for OpenSettings {
    fn default() -> Self {
        Self {
            open_mode: "panel".into(),
            host: DEFAULT_HOST.into(),
            port: DEFAULT_PORT,
            token_ttl: DEFAULT_TTL,
            reuse_instance: true,
            allowed_origins: DEFAULT_ALLOWED_ORIGINS
                .iter()
                .map(|s| s.to_string())
                .collect(),
            extra: Map::new(),
        }
    }
}

fn as_int(value: &Value, key: &str, lo: i64, hi: i64) -> Result<i64, SettingsError> {
    match value {
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                if i < lo || i > hi {
                    return Err(SettingsError::with_key(
                        format!("'{key}' must be between {lo} and {hi}"),
                        key,
                    ));
                }
                return Ok(i);
            }
            Err(SettingsError::with_key(
                format!("'{key}' must be an integer"),
                key,
            ))
        }
        _ => Err(SettingsError::with_key(
            format!("'{key}' must be an integer"),
            key,
        )),
    }
}

fn as_bool(value: &Value, key: &str) -> Result<bool, SettingsError> {
    match value {
        Value::Bool(b) => Ok(*b),
        _ => Err(SettingsError::with_key(
            format!("'{key}' must be true or false"),
            key,
        )),
    }
}

impl OpenSettings {
    pub fn to_value(&self) -> Value {
        let mut map = Map::new();
        map.insert("openMode".into(), Value::String(self.open_mode.clone()));
        map.insert("host".into(), Value::String(self.host.clone()));
        map.insert("port".into(), Value::from(self.port as u64));
        map.insert("tokenTtl".into(), Value::from(self.token_ttl));
        map.insert("reuseInstance".into(), Value::Bool(self.reuse_instance));
        map.insert(
            "allowedOrigins".into(),
            Value::Array(
                self.allowed_origins
                    .iter()
                    .map(|o| Value::String(o.clone()))
                    .collect(),
            ),
        );
        for (key, value) in &self.extra {
            map.entry(key.clone()).or_insert_with(|| value.clone());
        }
        Value::Object(map)
    }

    pub fn from_value(value: &Value) -> Result<OpenSettings, SettingsError> {
        let data = match value {
            Value::Object(map) => map,
            _ => return Err(SettingsError::new("Settings must be a JSON object")),
        };
        let pick = |camel: &str, snake: &str| data.get(camel).or_else(|| data.get(snake));
        let raw_mode = pick("openMode", "open_mode").cloned().unwrap_or(Value::String("panel".into()));
        let open_mode = match raw_mode {
            Value::String(s) if OPEN_MODES.contains(&s.as_str()) => s,
            _ => {
                return Err(SettingsError::with_key(
                    "'openMode' must be 'panel' or 'window'",
                    "openMode",
                ))
            }
        };
        let host = match data.get("host") {
            None => DEFAULT_HOST.to_string(),
            Some(Value::String(s)) => {
                let trimmed = s.trim();
                if trimmed.is_empty() || s.chars().count() > 255 || s.chars().any(|c| c.is_whitespace()) {
                    return Err(SettingsError::with_key(
                        "'host' must be a host name or address",
                        "host",
                    ));
                }
                trimmed.to_string()
            }
            Some(_) => {
                return Err(SettingsError::with_key(
                    "'host' must be a host name or address",
                    "host",
                ))
            }
        };
        let port = match data.get("port") {
            None => DEFAULT_PORT as i64,
            Some(v) => as_int(v, "port", 1, 65535)?,
        } as u16;
        let ttl_value = pick("tokenTtl", "token_ttl").cloned().unwrap_or(Value::from(DEFAULT_TTL));
        let token_ttl = as_int(&ttl_value, "tokenTtl", MIN_TTL, MAX_TTL)?;
        let reuse_value = pick("reuseInstance", "reuse_instance")
            .cloned()
            .unwrap_or(Value::Bool(true));
        let reuse_instance = as_bool(&reuse_value, "reuseInstance")?;
        let origins_value = pick("allowedOrigins", "allowed_origins").cloned();
        let allowed_origins = match origins_value {
            None => DEFAULT_ALLOWED_ORIGINS.iter().map(|s| s.to_string()).collect(),
            Some(Value::Array(items)) => {
                let mut out = Vec::new();
                for item in items {
                    match item {
                        Value::String(s) if !s.is_empty() => out.push(s),
                        _ => {
                            return Err(SettingsError::with_key(
                                "'allowedOrigins' must be a list of origin patterns",
                                "allowedOrigins",
                            ))
                        }
                    }
                }
                out
            }
            Some(_) => {
                return Err(SettingsError::with_key(
                    "'allowedOrigins' must be a list of origin patterns",
                    "allowedOrigins",
                ))
            }
        };
        let known = [
            "openMode",
            "open_mode",
            "host",
            "port",
            "tokenTtl",
            "token_ttl",
            "reuseInstance",
            "reuse_instance",
            "allowedOrigins",
            "allowed_origins",
        ];
        let mut extra = Map::new();
        for (key, value) in data {
            if !known.contains(&key.as_str()) {
                extra.insert(key.clone(), value.clone());
            }
        }
        Ok(OpenSettings {
            open_mode,
            host,
            port,
            token_ttl,
            reuse_instance,
            allowed_origins,
            extra,
        })
    }

    pub fn web_base(&self) -> String {
        let host = if self.host.contains(':') && !self.host.starts_with('[') {
            format!("[{}]", self.host)
        } else {
            self.host.clone()
        };
        format!("http://{host}:{}", self.port)
    }
}

/// Load and save [`OpenSettings`] atomically.
#[derive(Debug, Clone)]
pub struct SettingsStore {
    pub path: PathBuf,
}

impl Default for SettingsStore {
    fn default() -> Self {
        Self::new(None)
    }
}

impl SettingsStore {
    pub fn new(path: Option<PathBuf>) -> Self {
        Self {
            path: path.unwrap_or_else(|| config_dir(false).join(SETTINGS_FILE)),
        }
    }

    pub fn load(&self) -> Result<OpenSettings, SettingsError> {
        let raw = match std::fs::read_to_string(&self.path) {
            Ok(text) => text,
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(OpenSettings::default()),
            Err(err) => {
                return Err(SettingsError::new(format!(
                    "Could not read settings file: {err}"
                )))
            }
        };
        let value: Value = serde_json::from_str(&raw)
            .map_err(|err| SettingsError::new(format!("Settings file is not valid JSON: {err}")))?;
        OpenSettings::from_value(&value)
    }

    pub fn save(&self, settings: &OpenSettings) -> Result<OpenSettings, SettingsError> {
        let mut text = serde_json::to_string_pretty(&settings.to_value())
            .map_err(|err| SettingsError::new(format!("Could not serialise settings: {err}")))?;
        text.push('\n');
        atomic_write(&self.path, text.as_bytes(), 0o600)
            .map_err(|err| SettingsError::new(format!("Could not write settings file: {err}")))?;
        Ok(settings.clone())
    }

    /// Merge `changes` into the stored settings. Keys use the camelCase names
    /// of the JSON file (`openMode`, `allowedOrigins`, ...) or their snake_case
    /// aliases.
    pub fn update(&self, changes: &[(&str, Value)]) -> Result<OpenSettings, SettingsError> {
        let mut current = match self.load()?.to_value() {
            Value::Object(map) => map,
            _ => Map::new(),
        };
        for (key, value) in changes {
            if value.is_null() {
                continue;
            }
            let name = match *key {
                "open_mode" => "openMode",
                "token_ttl" => "tokenTtl",
                "reuse_instance" => "reuseInstance",
                "allowed_origins" => "allowedOrigins",
                other => other,
            };
            current.insert(name.to_string(), value.clone());
        }
        let updated = OpenSettings::from_value(&Value::Object(current))?;
        self.save(&updated)
    }

    pub fn set_open_mode(&self, mode: &str) -> Result<OpenSettings, SettingsError> {
        if !OPEN_MODES.contains(&mode) {
            return Err(SettingsError::with_key(
                "'openMode' must be 'panel' or 'window'",
                "openMode",
            ));
        }
        self.update(&[("openMode", Value::String(mode.to_string()))])
    }

    pub fn get_open_mode(&self) -> Result<String, SettingsError> {
        Ok(self.load()?.open_mode)
    }

    pub fn web_base(&self, settings: Option<&OpenSettings>) -> Result<String, SettingsError> {
        match settings {
            Some(s) => Ok(s.web_base()),
            None => Ok(self.load()?.web_base()),
        }
    }
}

/// True when `path` is a regular file with permissions limited to the current user (POSIX).
pub fn is_private_file(path: &Path) -> bool {
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        match std::fs::symlink_metadata(path) {
            Ok(meta) => meta.file_type().is_file() && (meta.mode() & 0o077) == 0 && meta.uid() == current_uid(),
            Err(_) => false,
        }
    }
    #[cfg(not(unix))]
    {
        path.is_file()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn defaults_round_trip() {
        let settings = OpenSettings::default();
        let value = settings.to_value();
        assert_eq!(value["openMode"], "panel");
        assert_eq!(value["port"], 8000);
        assert_eq!(OpenSettings::from_value(&value).unwrap(), settings);
    }

    #[test]
    fn snake_case_aliases_are_accepted() {
        let value = json!({
            "open_mode": "window",
            "token_ttl": 60,
            "reuse_instance": false,
            "allowed_origins": ["https://app.example"],
            "custom": 1
        });
        let settings = OpenSettings::from_value(&value).unwrap();
        assert_eq!(settings.open_mode, "window");
        assert_eq!(settings.token_ttl, 60);
        assert!(!settings.reuse_instance);
        assert_eq!(settings.allowed_origins, vec!["https://app.example".to_string()]);
        assert_eq!(settings.extra["custom"], 1);
    }

    #[test]
    fn invalid_values_are_rejected() {
        assert_eq!(
            OpenSettings::from_value(&json!({"openMode": "fullscreen"})).unwrap_err().key.as_deref(),
            Some("openMode")
        );
        assert_eq!(
            OpenSettings::from_value(&json!({"port": 0})).unwrap_err().key.as_deref(),
            Some("port")
        );
        assert_eq!(
            OpenSettings::from_value(&json!({"port": true})).unwrap_err().key.as_deref(),
            Some("port")
        );
        assert_eq!(
            OpenSettings::from_value(&json!({"tokenTtl": 5})).unwrap_err().key.as_deref(),
            Some("tokenTtl")
        );
        assert_eq!(
            OpenSettings::from_value(&json!({"reuseInstance": "yes"})).unwrap_err().key.as_deref(),
            Some("reuseInstance")
        );
        assert!(OpenSettings::from_value(&json!([])).is_err());
    }

    #[test]
    fn web_base_brackets_ipv6() {
        let mut settings = OpenSettings::default();
        settings.host = "::1".into();
        settings.port = 9000;
        assert_eq!(settings.web_base(), "http://[::1]:9000");
    }

    #[test]
    fn store_round_trip_in_temp_dir() {
        let dir = std::env::temp_dir().join(format!("formularly-settings-{}", crate::util::random_hex_id(6)));
        std::fs::create_dir_all(&dir).unwrap();
        let store = SettingsStore::new(Some(dir.join("settings.json")));
        assert_eq!(store.load().unwrap(), OpenSettings::default());
        store.set_open_mode("window").unwrap();
        assert_eq!(store.get_open_mode().unwrap(), "window");
        store
            .update(&[("allowedOrigins", json!(["https://app.example"]))])
            .unwrap();
        let loaded = store.load().unwrap();
        assert_eq!(loaded.open_mode, "window");
        assert_eq!(loaded.allowed_origins, vec!["https://app.example".to_string()]);
        assert!(store.set_open_mode("fullscreen").is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
