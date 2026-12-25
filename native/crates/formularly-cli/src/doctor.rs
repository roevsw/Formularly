//! Windows installation diagnostics (`formularly doctor`).
//!
//! The doctor inspects an installed copy without changing anything: the
//! executable and support files, the `Formularly.Equation` class and file
//! association in both registry views, the Programs and Features entry, the
//! Start-menu and desktop shortcuts, the per-user data folders and, when a
//! report from `check-ole.ps1` is supplied, the COM activation results.
//!
//! Every registry read goes through a small snapshot abstraction. `--snapshot`
//! accepts the same `{Key, Name, Value}` list as an installation plan or the
//! `verify.ps1 -RegistrySnapshot` file, so the checks can run on any system
//! without reading or depending on the machine's own registration. On Windows
//! without a snapshot the values are read with `reg.exe`, which reads both
//! registry views without changing them.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use formularly_core::{PRODUCT_VERSION, PROGID, REGISTERED_CLSID};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::path::Path;

pub const DOCTOR_HELP: &str = "\
Check a Formularly installation.

Usage:
  formularly doctor [options]

Options:
  --install-dir DIR      Installation folder (default: the per-user or machine folder for the scope)
  --scope auto|machine|user  Registration scope to check (default: auto)
  --snapshot FILE        Read registry values, files, shortcuts and activation data from JSON
  --plan FILE            Validate the installation against a dry-run installation plan
  --check-ole FILE       Include a JSON report produced by scripts/windows/check-ole.ps1 -Json
                         (UTF-8 or UTF-16 with a byte-order mark)
  --data-dir DIR         Per-user Formularly data folder (default: %LOCALAPPDATA%\\Formularly)
  --expect-version V     Version the installation is expected to have (default: this build)
  --skip-files           Leave the installed files and shortcuts unchecked
  --skip-registry        Leave the registry unchecked
  --json                 Print the report as JSON
  -h, --help             Print this help and exit

Exit codes: 0 when no check failed, 1 when a check failed, 2 for a usage error.
";

const CLSID: &str = REGISTERED_CLSID;
const PROG_ID: &str = PROGID;
const EQE_PROG_ID: &str = "Formularly.EquationFile";
const FORMATS: &str = "Formularly Equation Data,Formularly Equation,CF_METAFILEPICT,CF_ENHMETAFILE,CF_UNICODETEXT";
const DATA_FORMATS: [&str; 6] = [
    "Formularly Equation Data",
    "Formularly Equation",
    "CF_METAFILEPICT",
    "CF_ENHMETAFILE",
    "CF_UNICODETEXT",
    "LaTeX",
];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Status {
    Pass,
    Fail,
    Warn,
    Skip,
}

impl Status {
    fn as_str(self) -> &'static str {
        match self {
            Status::Pass => "PASS",
            Status::Fail => "FAIL",
            Status::Warn => "WARN",
            Status::Skip => "SKIP",
        }
    }
}

#[derive(Clone, Debug)]
struct Check {
    group: &'static str,
    id: String,
    title: String,
    status: Status,
    detail: String,
    repair: String,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Scope {
    Machine,
    User,
}

impl Scope {
    fn label(self) -> &'static str {
        match self {
            Scope::Machine => "machine",
            Scope::User => "per-user",
        }
    }

    fn hive(self) -> &'static str {
        match self {
            Scope::Machine => "HKLM",
            Scope::User => "HKCU",
        }
    }

    fn other_hive(self) -> &'static str {
        match self {
            Scope::Machine => "HKCU",
            Scope::User => "HKLM",
        }
    }

    fn parse(text: &str) -> Option<Self> {
        match text.trim().to_ascii_lowercase().as_str() {
            "machine" | "all-users" | "allusers" | "system" => Some(Scope::Machine),
            "user" | "per-user" | "peruser" | "current" => Some(Scope::User),
            _ => None,
        }
    }
}

#[derive(Clone, Debug, Default)]
struct Counts {
    pass: usize,
    fail: usize,
    warn: usize,
    skip: usize,
}

#[derive(Clone, Debug)]
struct Report {
    version: String,
    ok: bool,
    scope: String,
    install_dir: String,
    registry_source: String,
    counts: Counts,
    checks: Vec<Check>,
}

impl Report {
    fn to_json(&self) -> Value {
        let checks: Vec<Value> = self
            .checks
            .iter()
            .map(|check| {
                json!({
                    "group": check.group,
                    "id": check.id,
                    "title": check.title,
                    "status": check.status.as_str(),
                    "detail": check.detail,
                    "repair": check.repair,
                })
            })
            .collect();
        json!({
            "product": "Formularly",
            "version": self.version,
            "ok": self.ok,
            "scope": self.scope,
            "installDir": self.install_dir,
            "registrySource": self.registry_source,
            "counts": {
                "pass": self.counts.pass,
                "fail": self.counts.fail,
                "warn": self.counts.warn,
                "skip": self.counts.skip,
            },
            "checks": checks,
        })
    }

    fn render_text(&self) -> String {
        let mut out = String::new();
        out.push_str("Formularly installation doctor\n");
        out.push_str(&format!("Version: {}\n", self.version));
        out.push_str(&format!("Scope: {}\n", self.scope));
        out.push_str(&format!("Install folder: {}\n", self.install_dir));
        out.push_str(&format!("Registry source: {}\n\n", self.registry_source));
        for check in &self.checks {
            out.push_str(&format!(
                "[{}] {}: {} - {}\n",
                check.status.as_str(),
                check.id,
                check.title,
                check.detail
            ));
            if !check.repair.is_empty() {
                out.push_str(&format!("       repair: {}\n", check.repair));
            }
        }
        out.push_str(&format!(
            "\n{} checks: {} passed, {} failed, {} warnings, {} skipped\n",
            self.checks.len(),
            self.counts.pass,
            self.counts.fail,
            self.counts.warn,
            self.counts.skip
        ));
        out
    }
}

struct Builder {
    checks: Vec<Check>,
}

impl Builder {
    fn new() -> Self {
        Builder { checks: Vec::new() }
    }

    #[allow(clippy::too_many_arguments)]
    fn add(
        &mut self,
        group: &'static str,
        id: impl Into<String>,
        title: impl Into<String>,
        status: Status,
        detail: impl Into<String>,
        repair: impl Into<String>,
    ) {
        self.checks.push(Check {
            group,
            id: id.into(),
            title: title.into(),
            status,
            detail: detail.into(),
            repair: repair.into(),
        });
    }

    fn pass(&mut self, group: &'static str, id: impl Into<String>, title: impl Into<String>, detail: impl Into<String>) {
        self.add(group, id, title, Status::Pass, detail, "");
    }

    fn fail(
        &mut self,
        group: &'static str,
        id: impl Into<String>,
        title: impl Into<String>,
        detail: impl Into<String>,
        repair: impl Into<String>,
    ) {
        self.add(group, id, title, Status::Fail, detail, repair);
    }

    fn warn(
        &mut self,
        group: &'static str,
        id: impl Into<String>,
        title: impl Into<String>,
        detail: impl Into<String>,
        repair: impl Into<String>,
    ) {
        self.add(group, id, title, Status::Warn, detail, repair);
    }

    fn skip(&mut self, group: &'static str, id: impl Into<String>, title: impl Into<String>, detail: impl Into<String>) {
        self.add(group, id, title, Status::Skip, detail, "");
    }
}

// ---------------------------------------------------------------------------
// Registry keys and values
// ---------------------------------------------------------------------------

fn strip_prefix_ci<'a>(text: &'a str, prefix: &str) -> Option<&'a str> {
    if text.len() >= prefix.len() && text[..prefix.len()].eq_ignore_ascii_case(prefix) {
        Some(&text[prefix.len()..])
    } else {
        None
    }
}

/// Canonical form of a registry key: `HKLM\...` or `HKCU\...` with single
/// backslashes and no trailing separator. Returns `None` for another hive.
fn canonical_registry_key(raw: &str) -> Option<String> {
    let text = raw.trim().replace('/', "\\");
    if text.is_empty() {
        return None;
    }
    let prefixes: [(&str, &str); 8] = [
        ("Registry::HKEY_CURRENT_USER", "HKCU"),
        ("Registry::HKEY_LOCAL_MACHINE", "HKLM"),
        ("HKEY_CURRENT_USER", "HKCU"),
        ("HKEY_LOCAL_MACHINE", "HKLM"),
        ("HKCU:", "HKCU"),
        ("HKLM:", "HKLM"),
        ("HKCU\\", "HKCU"),
        ("HKLM\\", "HKLM"),
    ];
    let mut hive = None;
    let mut rest = "";
    for (prefix, name) in prefixes {
        if let Some(after) = strip_prefix_ci(&text, prefix) {
            hive = Some(name);
            rest = after;
            break;
        }
    }
    let hive = hive?;
    let parts: Vec<&str> = rest.trim_matches('\\').split('\\').filter(|part| !part.is_empty()).collect();
    if parts.is_empty() {
        return None;
    }
    Some(format!("{}\\{}", hive, parts.join("\\")))
}

fn canonical_registry_name(name: &str) -> String {
    let trimmed = name.trim();
    if trimmed.is_empty() || trimmed.eq_ignore_ascii_case("(default)") {
        String::new()
    } else {
        trimmed.to_string()
    }
}

#[derive(Clone, Debug, Default)]
struct RegistryData {
    values: BTreeMap<(String, String), String>,
}

/// Installed apps entries, below HKLM or HKCU.
const UNINSTALL_ROOT: &str = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall";

impl RegistryData {
    fn insert(&mut self, key: &str, name: &str, value: &str) -> bool {
        let Some(key) = canonical_registry_key(key) else {
            return false;
        };
        let name = canonical_registry_name(name);
        self.values.insert((key.to_ascii_lowercase(), name.to_ascii_lowercase()), value.to_string());
        true
    }

    fn get(&self, key: &str, name: &str) -> Option<&str> {
        let key = canonical_registry_key(key)?;
        let name = canonical_registry_name(name);
        self.values
            .get(&(key.to_ascii_lowercase(), name.to_ascii_lowercase()))
            .map(String::as_str)
    }

    fn has_prefix(&self, key: &str) -> bool {
        let Some(key) = canonical_registry_key(key) else {
            return false;
        };
        let prefix = format!("{}\\", key.to_ascii_lowercase());
        self.values.keys().any(|(entry, _)| entry == &key.to_ascii_lowercase() || entry.starts_with(&prefix))
    }

    fn scope_registered(&self, hive: &str) -> bool {
        let prefix = format!("{}\\software\\classes\\", hive.to_ascii_lowercase());
        let clsid = CLSID.to_ascii_lowercase();
        self.uninstall_entry_key(hive).is_some()
            || self
                .values
                .keys()
                .any(|(key, _)| key.starts_with(&prefix) && (key.contains("formularly") || key.contains(&clsid)))
    }

    /// The Installed apps entry of Formularly in `hive`: the script installer
    /// writes `Uninstall\Formularly`, Windows Installer writes
    /// `Uninstall\{ProductCode}`; either is recognised by its DisplayName.
    fn uninstall_entry_key(&self, hive: &str) -> Option<String> {
        let root = format!("{}\\{}", hive, UNINSTALL_ROOT).to_ascii_lowercase();
        let named = format!("{root}\\formularly");
        if self.has_prefix(&named) {
            return Some(named);
        }
        let prefix = format!("{root}\\");
        self.values
            .iter()
            .filter(|((key, name), value)| {
                key.starts_with(&prefix)
                    && !key[prefix.len()..].contains('\\')
                    && name == "displayname"
                    && value.trim().eq_ignore_ascii_case("Formularly")
            })
            .map(|((key, _), _)| key.clone())
            .min()
    }
}

fn registry_hive_name(key: &str) -> Option<&'static str> {
    let canonical = canonical_registry_key(key)?;
    let upper = canonical.to_ascii_uppercase();
    if upper.starts_with("HKLM\\") {
        Some("HKEY_LOCAL_MACHINE")
    } else if upper.starts_with("HKCU\\") {
        Some("HKEY_CURRENT_USER")
    } else {
        None
    }
}

/// Parse the output of `reg.exe query KEY /s` into registry values.
fn parse_reg_query_output(text: &str, into: &mut RegistryData) -> usize {
    let text = text.trim_start_matches('\u{feff}');
    let mut current: Option<String> = None;
    let mut added = 0;
    for raw_line in text.lines() {
        let line = raw_line.trim_end_matches('\r');
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        if trimmed.to_ascii_uppercase().starts_with("HKEY_") {
            current = Some(trimmed.to_string());
            continue;
        }
        let Some(key) = current.as_deref() else { continue };
        if !line.starts_with(' ') && !line.starts_with('\t') {
            continue;
        }
        let Some((name, kind, data)) = split_reg_query_line(trimmed) else { continue };
        if kind.eq_ignore_ascii_case("REG_DWORD") {
            let normalized = if let Some(hex) = data.strip_prefix("0x").or_else(|| data.strip_prefix("0X")) {
                u32::from_str_radix(hex, 16).map(|value| value.to_string()).unwrap_or_else(|_| data.to_string())
            } else {
                data.to_string()
            };
            if into.insert(key, &name, &normalized) {
                added += 1;
            }
        } else if into.insert(key, &name, &data) {
            added += 1;
        }
    }
    added
}

fn split_reg_query_line(line: &str) -> Option<(String, String, String)> {
    let bytes = line.as_bytes();
    let first_gap = find_gap(bytes, 0)?;
    let name = line[..first_gap].trim().to_string();
    let after_first = first_gap + gap_len(bytes, first_gap);
    if let Some(second_gap) = find_gap(bytes, after_first) {
        let kind = line[after_first..second_gap].trim().to_string();
        let after_second = second_gap + gap_len(bytes, second_gap);
        let data = line[after_second..].trim_end().to_string();
        if kind.to_ascii_uppercase().starts_with("REG_") {
            return Some((name, kind, data));
        }
        return None;
    }
    let kind = line[after_first..].trim().to_string();
    if kind.to_ascii_uppercase().starts_with("REG_") {
        Some((name, kind, String::new()))
    } else {
        None
    }
}

fn find_gap(bytes: &[u8], from: usize) -> Option<usize> {
    let mut index = from;
    while index + 1 < bytes.len() {
        if bytes[index] == b' ' && bytes[index + 1] == b' ' {
            return Some(index);
        }
        index += 1;
    }
    None
}

fn gap_len(bytes: &[u8], at: usize) -> usize {
    let mut length = 0;
    while at + length < bytes.len() && bytes[at + length] == b' ' {
        length += 1;
    }
    length
}

fn live_registry_keys() -> Vec<String> {
    let mut keys = Vec::new();
    for hive in ["HKLM", "HKCU"] {
        keys.push(format!("{hive}\\Software\\Classes\\{PROG_ID}"));
        keys.push(format!("{hive}\\Software\\Classes\\{PROG_ID}.1"));
        keys.push(format!("{hive}\\Software\\Classes\\CLSID\\{CLSID}"));
        keys.push(format!("{hive}\\Software\\Classes\\WOW6432Node\\{PROG_ID}"));
        keys.push(format!("{hive}\\Software\\Classes\\WOW6432Node\\{PROG_ID}.1"));
        keys.push(format!("{hive}\\Software\\Classes\\WOW6432Node\\CLSID\\{CLSID}"));
        keys.push(format!("{hive}\\Software\\Classes\\.eqe"));
        keys.push(format!("{hive}\\Software\\Classes\\{EQE_PROG_ID}"));
        keys.push(format!("{hive}\\Software\\Classes\\WOW6432Node\\{EQE_PROG_ID}"));
        keys.push(format!("{hive}\\Software\\Classes\\formularly"));
        keys.push(format!("{hive}\\Software\\Classes\\WOW6432Node\\formularly"));
        // The whole list: an MSI installation is filed under its product code.
        keys.push(format!("{hive}\\{UNINSTALL_ROOT}"));
        keys.push(format!("{hive}\\Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\formularly.exe"));
        keys.push(format!("{hive}\\Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\WOW6432Node\\formularly.exe"));
    }
    keys
}

fn read_live_registry() -> RegistryData {
    let mut data = RegistryData::default();
    if !cfg!(windows) {
        return data;
    }
    for key in live_registry_keys() {
        let Some(full_hive) = registry_hive_name(&key) else { continue };
        let suffix = key.split_once('\\').map(|(_, rest)| rest).unwrap_or("");
        let query_key = format!("{full_hive}\\{suffix}");
        let output = std::process::Command::new("reg.exe")
            .arg("query")
            .arg(&query_key)
            .arg("/s")
            .arg("/reg:64")
            .output()
            .or_else(|_| {
                std::process::Command::new("reg.exe")
                    .arg("query")
                    .arg(&query_key)
                    .arg("/s")
                    .output()
            });
        if let Ok(output) = output {
            if output.status.success() {
                let text = String::from_utf8_lossy(&output.stdout);
                parse_reg_query_output(&text, &mut data);
            }
        }
    }
    data
}

// ---------------------------------------------------------------------------
// Snapshot input
// ---------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum EntryKind {
    File,
    Dir,
}

#[derive(Clone, Debug)]
struct VirtualEntry {
    kind: EntryKind,
    content: Option<String>,
}

#[derive(Clone, Debug)]
struct ShortcutState {
    location: String,
    path: String,
    target: String,
    exists: bool,
}

#[derive(Clone, Debug, Default)]
struct DataSnapshot {
    ole_sessions: Option<u64>,
    runtime: Option<bool>,
    certificates: Option<bool>,
}

#[derive(Clone, Debug)]
struct CopyEntry {
    to: String,
    kind: String,
}

#[derive(Clone, Debug, Default)]
struct Snapshot {
    registry: Vec<(String, String, String)>,
    install_dir: Option<String>,
    executable: Option<String>,
    version: Option<String>,
    scope: Option<String>,
    data_dir: Option<String>,
    files: Option<BTreeMap<String, VirtualEntry>>,
    shortcuts: Option<Vec<ShortcutState>>,
    activation: Option<Value>,
    data: Option<DataSnapshot>,
    copy_files: Vec<CopyEntry>,
    has_registry: bool,
}

fn json_string_field<'a>(map: &'a serde_json::Map<String, Value>, names: &[&str]) -> Option<&'a str> {
    for name in names {
        if let Some(value) = map.get(*name) {
            if let Some(text) = value.as_str() {
                return Some(text);
            }
        }
    }
    None
}

fn value_to_string(value: &Value) -> String {
    match value {
        Value::String(text) => text.clone(),
        Value::Null => String::new(),
        Value::Bool(flag) => flag.to_string(),
        Value::Number(number) => number.to_string(),
        other => other.to_string(),
    }
}

fn normalize_win_path(raw: &str) -> String {
    let replaced = raw.trim().replace('/', "\\");
    let unc = replaced.starts_with("\\\\");
    let body = replaced.trim_start_matches('\\');
    let parts: Vec<&str> = body.split('\\').filter(|part| !part.is_empty()).collect();
    let joined = parts.join("\\");
    let result = if unc { format!("\\\\{joined}") } else { joined };
    result.to_ascii_lowercase()
}

fn parse_registry_entries(array: &[Value], label: &str) -> CliResult<Vec<(String, String, String)>> {
    let mut entries = Vec::new();
    for (index, item) in array.iter().enumerate() {
        let Some(map) = item.as_object() else {
            return Err(CliError::failure(format!(
                "{label}: registry entry {} is not an object",
                index + 1
            )));
        };
        let key = json_string_field(map, &["Key", "key"]).ok_or_else(|| {
            CliError::failure(format!("{label}: registry entry {} has no Key", index + 1))
        })?;
        let name = json_string_field(map, &["Name", "name"]).unwrap_or("");
        let value = map
            .get("Value")
            .or_else(|| map.get("value"))
            .map(value_to_string)
            .unwrap_or_default();
        entries.push((key.to_string(), name.to_string(), value));
    }
    Ok(entries)
}

fn parse_snapshot_value(root: &Value, label: &str) -> CliResult<Snapshot> {
    let mut snapshot = Snapshot::default();
    match root {
        Value::Array(items) => {
            snapshot.registry = parse_registry_entries(items, label)?;
            snapshot.has_registry = true;
        }
        Value::Object(map) => {
            if let Some(registry) = map.get("registry").or_else(|| map.get("values")) {
                if let Some(items) = registry.as_array() {
                    snapshot.registry = parse_registry_entries(items, label)?;
                    snapshot.has_registry = true;
                }
            } else if map.contains_key("Key") || map.contains_key("key") {
                snapshot.registry = parse_registry_entries(&[Value::Object(map.clone())], label)?;
                snapshot.has_registry = true;
            }
            if let Some(text) = json_string_field(map, &["installDir", "install_dir", "InstallDir"]) {
                snapshot.install_dir = Some(text.to_string());
            }
            if let Some(text) = json_string_field(map, &["executable", "Executable"]) {
                snapshot.executable = Some(text.to_string());
            }
            if let Some(text) = json_string_field(map, &["version", "Version"]) {
                snapshot.version = Some(text.to_string());
            }
            if let Some(text) = json_string_field(map, &["scope", "Scope"]) {
                snapshot.scope = Some(text.to_string());
            }
            if let Some(text) = json_string_field(map, &["dataDir", "data_dir", "DataDir"]) {
                snapshot.data_dir = Some(text.to_string());
            }
            if let Some(files) = map.get("files").and_then(Value::as_array) {
                let mut virtual_files: BTreeMap<String, VirtualEntry> = BTreeMap::new();
                let mut saw_virtual = false;
                for item in files {
                    match item {
                        Value::String(path) => {
                            let kind = if path.ends_with('/') || path.ends_with('\\') {
                                EntryKind::Dir
                            } else {
                                EntryKind::File
                            };
                            virtual_files.insert(normalize_win_path(path), VirtualEntry { kind, content: None });
                            saw_virtual = true;
                        }
                        Value::Object(entry) => {
                            if entry.contains_key("From") || entry.contains_key("from") || entry.contains_key("To") || entry.contains_key("to") {
                                if let Some(to) = json_string_field(entry, &["To", "to"]) {
                                    snapshot.copy_files.push(CopyEntry {
                                        to: to.to_string(),
                                        kind: json_string_field(entry, &["Kind", "kind"]).unwrap_or("file").to_string(),
                                    });
                                }
                                continue;
                            }
                            let Some(path) = json_string_field(entry, &["Path", "path"]) else { continue };
                            let kind = match json_string_field(entry, &["Kind", "kind"]).map(|text| text.to_ascii_lowercase()) {
                                Some(text) if text == "dir" || text == "directory" || text == "folder" => EntryKind::Dir,
                                _ => EntryKind::File,
                            };
                            let exists = entry.get("Exists").or_else(|| entry.get("exists")).and_then(Value::as_bool).unwrap_or(true);
                            let content = json_string_field(entry, &["Content", "content"]).map(str::to_string);
                            let normalized = normalize_win_path(path);
                            if exists {
                                virtual_files.insert(normalized, VirtualEntry { kind, content });
                            } else {
                                virtual_files.remove(&normalized);
                            }
                            saw_virtual = true;
                        }
                        _ => {}
                    }
                }
                if saw_virtual {
                    snapshot.files = Some(virtual_files);
                }
            }
            if let Some(shortcuts) = map.get("shortcuts").and_then(Value::as_array) {
                let mut list = Vec::new();
                for item in shortcuts {
                    if let Some(entry) = item.as_object() {
                        let location = json_string_field(entry, &["Location", "location"]).unwrap_or("").to_string();
                        let name = json_string_field(entry, &["Name", "name"]).unwrap_or("Formularly.lnk").to_string();
                        let path = json_string_field(entry, &["Path", "path"]).unwrap_or(&name).to_string();
                        let target = json_string_field(entry, &["Target", "target"]).unwrap_or("").to_string();
                        let exists = entry.get("Exists").or_else(|| entry.get("exists")).and_then(Value::as_bool).unwrap_or(true);
                        let location = if location.is_empty() {
                            if path.to_ascii_lowercase().contains("start menu") {
                                "start-menu".to_string()
                            } else {
                                "desktop".to_string()
                            }
                        } else {
                            location
                        };
                        list.push(ShortcutState { location, path, target, exists });
                    }
                }
                snapshot.shortcuts = Some(list);
            }
            if let Some(activation) = map.get("activation") {
                snapshot.activation = Some(activation.clone());
            }
            if let Some(data) = map.get("data").and_then(Value::as_object) {
                let mut parsed = DataSnapshot::default();
                parsed.ole_sessions = data
                    .get("oleSessions")
                    .or_else(|| data.get("ole_sessions"))
                    .or_else(|| data.get("ole"))
                    .and_then(Value::as_u64);
                parsed.runtime = data
                    .get("runtime")
                    .or_else(|| data.get("runtimeState"))
                    .or_else(|| data.get("runtime_state"))
                    .and_then(Value::as_bool);
                parsed.certificates = data
                    .get("certificates")
                    .or_else(|| data.get("certificatesPresent"))
                    .or_else(|| data.get("certificates_present"))
                    .and_then(Value::as_bool);
                snapshot.data = Some(parsed);
            }
        }
        _ => {
            return Err(CliError::failure(format!(
                "{label}: expected a JSON object or array"
            )))
        }
    }
    Ok(snapshot)
}

fn decode_json_text(bytes: &[u8]) -> Result<String, String> {
    if bytes.starts_with(&[0xFF, 0xFE, 0x00, 0x00]) || bytes.starts_with(&[0x00, 0x00, 0xFE, 0xFF]) {
        return Err("UTF-32 is not supported; the file must be UTF-8 or UTF-16".to_string());
    }
    if bytes.starts_with(&[0xFF, 0xFE]) {
        return decode_utf16_text(&bytes[2..], true);
    }
    if bytes.starts_with(&[0xFE, 0xFF]) {
        return decode_utf16_text(&bytes[2..], false);
    }
    let (body, offset) = if bytes.starts_with(&[0xEF, 0xBB, 0xBF]) {
        (&bytes[3..], 3)
    } else {
        (bytes, 0)
    };
    std::str::from_utf8(body).map(str::to_string).map_err(|error| {
        format!(
            "not valid UTF-8 and no UTF-16 byte-order mark (invalid UTF-8 at byte {})",
            offset + error.valid_up_to() + 1
        )
    })
}

fn decode_utf16_text(bytes: &[u8], little_endian: bool) -> Result<String, String> {
    if bytes.len() % 2 != 0 {
        return Err("UTF-16 text has an odd number of bytes".to_string());
    }
    let units: Vec<u16> = bytes
        .chunks_exact(2)
        .map(|pair| {
            if little_endian {
                u16::from_le_bytes([pair[0], pair[1]])
            } else {
                u16::from_be_bytes([pair[0], pair[1]])
            }
        })
        .collect();
    String::from_utf16(&units).map_err(|error| format!("invalid UTF-16: {error}"))
}

fn load_json_file(path: &str, label: &str) -> CliResult<Value> {
    let bytes = std::fs::read(path)
        .map_err(|error| CliError::failure(format!("{label}: cannot read {path}: {error}")))?;
    let text = decode_json_text(&bytes)
        .map_err(|error| CliError::failure(format!("{label}: cannot decode {path}: {error}")))?;
    serde_json::from_str(&text).map_err(|error| CliError::failure(format!("{label}: invalid JSON in {path}: {error}")))
}

fn load_snapshot(path: &str, label: &str) -> CliResult<Snapshot> {
    let value = load_json_file(path, label)?;
    parse_snapshot_value(&value, &format!("{label} {path}"))
}

// ---------------------------------------------------------------------------
// File access
// ---------------------------------------------------------------------------

enum FileAccess {
    Virtual(BTreeMap<String, VirtualEntry>),
    Live,
    Skipped(&'static str),
}

impl FileAccess {
    fn skipped_reason(&self) -> Option<&'static str> {
        match self {
            FileAccess::Skipped(reason) => Some(reason),
            _ => None,
        }
    }

    fn is_file(&self, path: &str) -> bool {
        match self {
            FileAccess::Virtual(entries) => entries
                .get(&normalize_win_path(path))
                .map(|entry| entry.kind == EntryKind::File)
                .unwrap_or(false),
            FileAccess::Live => Path::new(path).is_file(),
            FileAccess::Skipped(_) => false,
        }
    }

    fn is_dir(&self, path: &str) -> bool {
        match self {
            FileAccess::Virtual(entries) => {
                let key = normalize_win_path(path);
                if let Some(entry) = entries.get(&key) {
                    return entry.kind == EntryKind::Dir;
                }
                let prefix = format!("{key}\\");
                entries.keys().any(|entry| entry.starts_with(&prefix))
            }
            FileAccess::Live => Path::new(path).is_dir(),
            FileAccess::Skipped(_) => false,
        }
    }

    fn read_text(&self, path: &str) -> Option<String> {
        match self {
            FileAccess::Virtual(entries) => entries.get(&normalize_win_path(path)).and_then(|entry| entry.content.clone()),
            FileAccess::Live => std::fs::read_to_string(path).ok(),
            FileAccess::Skipped(_) => None,
        }
    }
}

fn join_display(base: &str, relative: &str) -> String {
    let separator = if base.contains('\\') && !base.contains('/') { '\\' } else { std::path::MAIN_SEPARATOR };
    let trimmed = base.trim_end_matches(['\\', '/']);
    let tail = relative.replace(['/', '\\'], &separator.to_string());
    format!("{trimmed}{separator}{tail}")
}

fn quoted_exe(exe: &str) -> String {
    let trimmed = exe.trim().trim_matches('"');
    format!("\"{trimmed}\"")
}

fn value_matches(expected: &str, actual: &str) -> bool {
    if expected == actual {
        return true;
    }
    let expected_lower = expected.to_ascii_lowercase();
    let actual_lower = actual.to_ascii_lowercase();
    if expected_lower == actual_lower && (expected.contains(':') || expected.contains("formularly.exe") || expected.contains("formularly.ico")) {
        return true;
    }
    false
}

fn normalize_command_path(raw: &str) -> String {
    raw.trim().trim_matches('"').replace('/', "\\").trim_end_matches('\\').to_ascii_lowercase()
}

fn local_server_path(value: &str) -> String {
    let trimmed = value.trim();
    if let Some(rest) = trimmed.strip_prefix('"') {
        if let Some(end) = rest.find('"') {
            return rest[..end].to_string();
        }
    }
    trimmed.split_whitespace().next().unwrap_or("").to_string()
}

// ---------------------------------------------------------------------------
// Checks
// ---------------------------------------------------------------------------

fn core_expected_values(exe_display: &str) -> Vec<(String, String)> {
    let exe = quoted_exe(exe_display);
    let icon = format!("{exe},0");
    let clsid_key = format!("CLSID\\{CLSID}");
    let prog_id_key = PROG_ID.to_string();
    let mut values = vec![
        (prog_id_key.clone(), "Formularly Equation".to_string()),
        (format!("{prog_id_key}\\CLSID"), CLSID.to_string()),
        (format!("{prog_id_key}\\Insertable"), String::new()),
        (format!("{prog_id_key}\\DefaultIcon"), icon.clone()),
        (
            format!("{prog_id_key}\\shell\\open\\command"),
            format!("{exe} --open-object \"%1\""),
        ),
        (format!("{prog_id_key}\\Protocol\\StdFileEditing\\Server"), exe.clone()),
        (format!("{prog_id_key}\\Protocol\\StdFileEditing\\Verb\\0"), "&Open".to_string()),
        (
            format!("{prog_id_key}\\Protocol\\StdFileEditing\\RequestDataFormats"),
            FORMATS.to_string(),
        ),
        (
            format!("{prog_id_key}\\Protocol\\StdFileEditing\\SetDataFormats"),
            FORMATS.to_string(),
        ),
        (clsid_key.clone(), "Formularly Equation".to_string()),
        (format!("{clsid_key}\\DefaultIcon"), icon),
        (format!("{clsid_key}\\ProgID"), PROG_ID.to_string()),
        (format!("{clsid_key}\\VersionIndependentProgID"), PROG_ID.to_string()),
        (format!("{clsid_key}\\LocalServer32"), exe),
        (format!("{clsid_key}\\InProcHandler32"), "ole32.dll".to_string()),
        (format!("{clsid_key}\\Verb\\0"), "&Open,0,2".to_string()),
        (format!("{clsid_key}\\Verb\\1"), "&Edit,0,2".to_string()),
        (format!("{clsid_key}\\AuxUserType\\2"), "Equation".to_string()),
        (format!("{clsid_key}\\AuxUserType\\3"), "Formularly Equation".to_string()),
        (format!("{clsid_key}\\MiscStatus"), "0".to_string()),
    ];
    for (index, format_name) in DATA_FORMATS.iter().enumerate() {
        values.push((format!("{clsid_key}\\DataFormats\\GetSet\\{index}"), format_name.to_string()));
    }
    values
}

fn check_class_view(
    builder: &mut Builder,
    reg: &RegistryData,
    scope: Scope,
    hive: &str,
    wow: bool,
    exe_display: &str,
) {
    let root = if wow {
        format!("{hive}\\Software\\Classes\\WOW6432Node")
    } else {
        format!("{hive}\\Software\\Classes")
    };
    let view_id = if wow { "32" } else { "64" };
    let view_title = if wow { "32-bit (WOW6432Node) class values" } else { "64-bit class values" };
    let expected = core_expected_values(exe_display);
    let mut mismatches = Vec::new();
    for (suffix, expected_value) in &expected {
        let key = format!("{root}\\{suffix}");
        match reg.get(&key, "") {
            None => mismatches.push(format!("{suffix}: missing")),
            Some(actual) => {
                if !value_matches(expected_value, actual) {
                    mismatches.push(format!("{suffix}: expected {expected_value:?}, found {actual:?}"));
                }
            }
        }
    }
    let id = format!("registry.{}.classes.{view_id}", scope.label());
    let title = format!("{view_title} under {root}");
    if mismatches.is_empty() {
        builder.pass(
            "registry",
            id,
            title,
            format!("{} values match under {}", expected.len(), root),
        );
    } else {
        let shown = mismatches.iter().take(4).cloned().collect::<Vec<_>>().join("; ");
        let more = if mismatches.len() > 4 {
            format!("; and {} more", mismatches.len() - 4)
        } else {
            String::new()
        };
        builder.fail(
            "registry",
            id,
            title,
            format!("{} of {} values differ under {}: {}{}", mismatches.len(), expected.len(), root, shown, more),
            "Run the Formularly installer again so the class and ProgID are written to both registry views; the registration must exist in the native view and in WOW6432Node.",
        );
    }
}

fn check_local_server(builder: &mut Builder, reg: &RegistryData, scope: Scope, hive: &str, exe_display: &str, fs: &FileAccess) {
    let key = format!("{hive}\\Software\\Classes\\CLSID\\{CLSID}\\LocalServer32");
    let id = format!("registry.{}.local-server32", scope.label());
    let title = "LocalServer32 names the installed executable";
    match reg.get(&key, "") {
        None => builder.fail(
            "registry",
            id,
            title,
            format!("{key} is missing"),
            "Register the class again with the installer or with formularly.exe /RegServer /Machine from an elevated PowerShell window.",
        ),
        Some(value) => {
            let found = local_server_path(value);
            let expected_key = normalize_command_path(exe_display);
            let found_key = normalize_command_path(&found);
            if found_key.is_empty() {
                builder.fail(
                    "registry",
                    id,
                    title,
                    format!("{key} is empty"),
                    "Register the class again with the installer so LocalServer32 points to formularly.exe.",
                );
            } else if found_key != expected_key {
                builder.fail(
                    "registry",
                    id,
                    title,
                    format!("found {found:?}, expected {exe_display:?}"),
                    "The registered server is not the executable in the install folder. Run the installer again or formularly.exe /RegServer /Machine from an elevated PowerShell window.",
                );
            } else {
                builder.pass("registry", id, title, format!("{value}"));
                if fs.skipped_reason().is_none() {
                    let exe_id = format!("registry.{}.local-server32-file", scope.label());
                    if fs.is_file(&found) {
                        builder.pass("registry", exe_id, "Registered server executable exists", found);
                    } else {
                        builder.fail(
                            "registry",
                            exe_id,
                            "Registered server executable exists",
                            format!("{found} was not found"),
                            "Reinstall Formularly or repair the registration so LocalServer32 points to an existing formularly.exe.",
                        );
                    }
                }
            }
        }
    }
}

fn command_mentions_exe(command: &str, exe_display: &str) -> bool {
    let lower = command.replace('/', "\\").to_ascii_lowercase();
    let exe = normalize_command_path(exe_display);
    lower.contains(&exe) || lower.contains("formularly.exe")
}

fn check_association(builder: &mut Builder, reg: &RegistryData, scope: Scope, hive: &str, exe_display: &str) {
    let classes = format!("{hive}\\Software\\Classes");
    let eqe_key = format!("{classes}\\.eqe");
    let id = format!("registry.{}.file-association", scope.label());
    let title = ".eqe files open in Formularly";
    let Some(value) = reg.get(&eqe_key, "") else {
        builder.fail(
            "registry",
            id,
            title,
            format!("{eqe_key} is missing"),
            "Run the installer again to register the .eqe file type.",
        );
        return;
    };
    let (prog_id, command_key) = if value.eq_ignore_ascii_case(PROG_ID) {
        (PROG_ID.to_string(), format!("{classes}\\{PROG_ID}\\shell\\open\\command"))
    } else if value.eq_ignore_ascii_case(EQE_PROG_ID) {
        (EQE_PROG_ID.to_string(), format!("{classes}\\{EQE_PROG_ID}\\shell\\open\\command"))
    } else {
        builder.fail(
            "registry",
            id,
            title,
            format!("{eqe_key} is {value:?}, expected {PROG_ID:?}"),
            "Run the installer again so .eqe is associated with Formularly.",
        );
        return;
    };
    match reg.get(&command_key, "") {
        Some(command) if command_mentions_exe(command, exe_display) && command.contains("%1") => {
            builder.pass("registry", id, title, format!(".eqe -> {prog_id} ({command})"));
        }
        Some(command) => {
            builder.fail(
                "registry",
                id,
                title,
                format!("{command_key} is {command:?}"),
                "The open command must start formularly.exe with the file argument. Run the installer again.",
            );
        }
        None => {
            builder.fail(
                "registry",
                id,
                title,
                format!("{command_key} is missing"),
                "Run the installer again to register the open command for .eqe files.",
            );
        }
    }
}

fn check_protocol(builder: &mut Builder, reg: &RegistryData, scope: Scope, hive: &str, exe_display: &str) {
    let key = format!("{hive}\\Software\\Classes\\formularly");
    let id = format!("registry.{}.protocol", scope.label());
    let title = "formularly:// address handler is registered";
    let mut problems = Vec::new();
    match reg.get(&key, "") {
        Some(value) if !value.trim().is_empty() => {}
        Some(_) => problems.push(format!("{key} default value is empty")),
        None => problems.push(format!("{key} is missing")),
    }
    // "URL Protocol" is an (empty) named value on the protocol key itself.
    if reg.get(&key, "URL Protocol").is_none() {
        problems.push(format!("{key} has no \"URL Protocol\" value"));
    }
    match reg.get(&format!("{key}\\shell\\open\\command"), "") {
        Some(command) if command_mentions_exe(command, exe_display) && command.contains("%1") => {}
        Some(command) => problems.push(format!("open command is {command:?}")),
        None => problems.push(format!("{key}\\shell\\open\\command is missing")),
    }
    if problems.is_empty() {
        builder.pass("registry", id, title, format!("{key} is complete"));
    } else {
        builder.fail(
            "registry",
            id,
            title,
            problems.join("; "),
            "Run the installer again to register the formularly:// protocol handler.",
        );
    }
}

fn check_uninstall_entry(
    builder: &mut Builder,
    reg: &RegistryData,
    scope: Scope,
    hive: &str,
    install_dir: &str,
    exe_display: &str,
    expected_version: &str,
    fs: &FileAccess,
) {
    let id = format!("registry.{}.uninstall-entry", scope.label());
    let title = "Programs and Features entry is present";
    let Some(key) = reg.uninstall_entry_key(hive) else {
        builder.fail(
            "registry",
            id,
            title,
            format!("{hive}\\{UNINSTALL_ROOT} has no Formularly entry"),
            "Run the installer again so Formularly appears in Installed apps with an uninstall command.",
        );
        return;
    };
    let mut problems = Vec::new();
    match reg.get(&key, "DisplayName") {
        Some(value) if value.eq_ignore_ascii_case("Formularly") => {}
        Some(value) => problems.push(format!("DisplayName is {value:?}")),
        None => problems.push("DisplayName is missing".to_string()),
    }
    match reg.get(&key, "Publisher") {
        Some(value) if !value.trim().is_empty() => {}
        Some(_) => problems.push("Publisher is empty".to_string()),
        None => problems.push("Publisher is missing".to_string()),
    }
    let mut version_detail = None;
    match reg.get(&key, "DisplayVersion") {
        Some(value) if !value.trim().is_empty() => {
            version_detail = Some(value.to_string());
        }
        _ => problems.push("DisplayVersion is missing".to_string()),
    }
    if let Some(location) = reg.get(&key, "InstallLocation") {
        if !location.trim().is_empty() && normalize_command_path(location) != normalize_command_path(install_dir) {
            problems.push(format!("InstallLocation is {location:?}, expected {install_dir:?}"));
        }
    }
    if let Some(icon) = reg.get(&key, "DisplayIcon") {
        // Windows Installer points the entry at its own copy of the package
        // icon (ARPPRODUCTICON); the script installer points it at the program.
        let msi_icon = icon.trim().trim_matches('"').to_ascii_lowercase().ends_with("\\formularly.ico");
        if !icon.trim().is_empty() && !command_mentions_exe(icon, exe_display) && !msi_icon {
            problems.push(format!("DisplayIcon is {icon:?}"));
        }
    } else {
        // Windows Installer keeps the icon in its own product record
        // (ProductIcon) and leaves DisplayIcon out of the entry.
        let by_msiexec = reg
            .get(&key, "UninstallString")
            .map(|command| command.to_ascii_lowercase().contains("msiexec"))
            .unwrap_or(false);
        if !by_msiexec {
            problems.push("DisplayIcon is missing".to_string());
        }
    }
    let mut uninstall_target = None;
    match reg.get(&key, "UninstallString") {
        Some(command) if !command.trim().is_empty() => {
            let lower = command.to_ascii_lowercase();
            if lower.contains("uninstall.ps1") {
                uninstall_target = Some(join_display(install_dir, "scripts/windows/uninstall.ps1"));
            } else if lower.contains("msiexec") {
                uninstall_target = Some("msiexec".to_string());
            }
        }
        _ => problems.push("UninstallString is missing".to_string()),
    }
    for value_name in ["NoModify", "NoRepair"] {
        if let Some(value) = reg.get(&key, value_name) {
            let normalized = value.trim().trim_start_matches("0x").trim_start_matches("0X");
            let is_one = value.trim() == "1" || normalized == "1";
            if !is_one {
                problems.push(format!("{value_name} is {value:?}, expected 1"));
            }
        }
    }
    if problems.is_empty() {
        builder.pass("registry", id, title, format!("{key} is complete"));
    } else {
        builder.fail(
            "registry",
            id,
            title,
            problems.join("; "),
            "Run the installer again so the uninstall entry has the expected name, version, icon and uninstall command.",
        );
    }
    if let Some(version) = version_detail {
        let version_id = format!("registry.{}.installed-version", scope.label());
        let version_title = "Installed version matches this build";
        if version.trim() == expected_version.trim() {
            builder.pass("registry", version_id, version_title, version);
        } else {
            builder.warn(
                "registry",
                version_id,
                version_title,
                format!("Installed version {version}, this build is {expected_version}"),
                "Run the installer for this build to update the installed copy.",
            );
        }
    }
    if let Some(target) = uninstall_target {
        if target != "msiexec" {
            let target_id = format!("registry.{}.uninstall-target", scope.label());
            let target_title = "The uninstall command points to an existing script";
            if fs.skipped_reason().is_some() {
                builder.skip("registry", target_id, target_title, "file checks are skipped");
            } else if fs.is_file(&target) {
                builder.pass("registry", target_id, target_title, target);
            } else {
                builder.fail(
                    "registry",
                    target_id,
                    target_title,
                    format!("{target} was not found"),
                    "Run the installer again so the uninstall script is present in the install folder.",
                );
            }
        }
    }
    let lower = reg
        .get(&key, "UninstallString")
        .unwrap_or("")
        .to_ascii_lowercase();
    let scope_id = format!("registry.{}.uninstall-scope", scope.label());
    let scope_title = "The uninstall command matches the registration scope";
    if lower.contains("uninstall.ps1") {
        let has_machine = lower.contains("-machinewide");
        if scope == Scope::Machine && !has_machine {
            builder.fail(
                "registry",
                scope_id,
                scope_title,
                format!("the machine-wide entry runs {:?} without -MachineWide", reg.get(&key, "UninstallString").unwrap_or("")),
                "Run the installer again so the uninstall command includes -MachineWide.",
            );
        } else if scope == Scope::User && has_machine {
            builder.warn(
                "registry",
                scope_id,
                scope_title,
                "the per-user entry includes -MachineWide",
                "Run the installer again to write the matching uninstall command.",
            );
        } else {
            builder.pass("registry", scope_id, scope_title, "uninstall command matches the scope");
        }
    } else if scope == Scope::Machine {
        builder.skip("registry", scope_id, scope_title, "the uninstall command does not use the script installer");
    } else {
        builder.skip("registry", scope_id, scope_title, "the uninstall command does not use the script installer");
    }
}

fn check_app_paths(builder: &mut Builder, reg: &RegistryData, scope: Scope, hive: &str, install_dir: &str, exe_display: &str) {
    let key = format!("{hive}\\Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\formularly.exe");
    let id = format!("registry.{}.app-paths", scope.label());
    let title = "App Paths entry for formularly.exe";
    if !reg.has_prefix(&key) {
        builder.skip("registry", id, title, "not configured (optional)");
        return;
    }
    let mut problems = Vec::new();
    match reg.get(&key, "") {
        Some(value) if normalize_command_path(value) == normalize_command_path(exe_display) => {}
        Some(value) => problems.push(format!("default value is {value:?}, expected {exe_display:?}")),
        None => problems.push("default value is missing".to_string()),
    }
    if let Some(path_value) = reg.get(&key, "Path") {
        if !normalize_command_path(path_value).contains(&normalize_command_path(install_dir)) {
            problems.push(format!("Path is {path_value:?}"));
        }
    }
    if problems.is_empty() {
        builder.pass("registry", id, title, exe_display);
    } else {
        builder.fail(
            "registry",
            id,
            title,
            problems.join("; "),
            "Run the installer again or remove the stale App Paths entry so it points to the current install folder.",
        );
    }
}

fn check_registry(
    builder: &mut Builder,
    reg: &RegistryData,
    scope: Scope,
    install_dir: &str,
    exe_display: &str,
    expected_version: &str,
    fs: &FileAccess,
) {
    let hive = scope.hive();
    let root = format!("{hive}\\Software\\Classes");
    check_class_view(builder, reg, scope, hive, false, exe_display);
    check_class_view(builder, reg, scope, hive, true, exe_display);
    check_local_server(builder, reg, scope, hive, exe_display, fs);

    let prog_id_key = format!("{root}\\{PROG_ID}");
    let clsid_key = format!("{root}\\CLSID\\{CLSID}");
    let mut links = Vec::new();
    if reg.get(&prog_id_key, "").is_none() {
        links.push(format!("{prog_id_key} is missing"));
    }
    if reg.get(&clsid_key, "").is_none() {
        links.push(format!("{clsid_key} is missing"));
    }
    let link_id = format!("registry.{}.progid-clsid", scope.label());
    let link_title = "ProgID and CLSID resolve to each other";
    if links.is_empty() {
        builder.pass(
            "registry",
            link_id,
            link_title,
            format!("{PROG_ID} -> {CLSID}"),
        );
    } else {
        builder.fail(
            "registry",
            link_id,
            link_title,
            links.join("; "),
            "Run the installer again so Formularly.Equation names its CLSID and the CLSID names its ProgID.",
        );
    }

    check_association(builder, reg, scope, hive, exe_display);
    check_protocol(builder, reg, scope, hive, exe_display);
    check_uninstall_entry(builder, reg, scope, hive, install_dir, exe_display, expected_version, fs);
    check_app_paths(builder, reg, scope, hive, install_dir, exe_display);

    let other_hive = scope.other_hive();
    if reg.scope_registered(other_hive) {
        let id = "registry.other-scope";
        let detail = if scope == Scope::Machine {
            "a per-user registration is also present under HKCU\\Software\\Classes"
        } else {
            "a machine-wide registration is also present under HKLM\\Software\\Classes"
        };
        let repair = if scope == Scope::Machine {
            "Windows prefers the per-user class. Remove the old per-user installation with its uninstaller before relying on the machine-wide registration."
        } else {
            "Use the machine-wide uninstaller if the per-user installation is no longer needed, or keep only one registration."
        };
        builder.warn("registry", id, "Only one registration scope is present", detail, repair);
    }
}

fn check_plan(
    builder: &mut Builder,
    plan: &Snapshot,
    reg: Option<&RegistryData>,
    fs: &FileAccess,
) {
    if plan.has_registry {
        let id = "plan.registry";
        let title = "Registry matches the installation plan";
        if let Some(reg) = reg {
            let mut mismatches = Vec::new();
            for (key, name, expected) in &plan.registry {
                let display_name = if name.is_empty() { "(default)" } else { name.as_str() };
                match reg.get(key, name) {
                    None => mismatches.push(format!("{key} [{display_name}] missing")),
                    Some(actual) => {
                        if !value_matches(expected, actual) {
                            mismatches.push(format!("{key} [{display_name}] expected {expected:?}, found {actual:?}"));
                        }
                    }
                }
            }
            if mismatches.is_empty() {
                builder.pass(
                    "plan",
                    id,
                    title,
                    format!("{} planned registry values match", plan.registry.len()),
                );
            } else {
                let shown = mismatches.iter().take(4).cloned().collect::<Vec<_>>().join("; ");
                let more = if mismatches.len() > 4 {
                    format!("; and {} more", mismatches.len() - 4)
                } else {
                    String::new()
                };
                builder.fail(
                    "plan",
                    id,
                    title,
                    format!("{} of {} planned values differ: {}{}", mismatches.len(), plan.registry.len(), shown, more),
                    "Run the installer again and compare its dry-run plan with the installation.",
                );
            }
        } else {
            builder.skip("plan", id, title, "the registry is unavailable in this run");
        }
    }
    if !plan.copy_files.is_empty() {
        let id = "plan.files";
        let title = "Installed files match the installation plan";
        if let Some(reason) = fs.skipped_reason() {
            builder.skip("plan", id, title, reason);
        } else {
            let mut missing = Vec::new();
            for entry in &plan.copy_files {
                let exists = if entry.kind.eq_ignore_ascii_case("directory") || entry.kind.eq_ignore_ascii_case("dir") {
                    fs.is_dir(&entry.to)
                } else {
                    fs.is_file(&entry.to)
                };
                if !exists {
                    missing.push(entry.to.clone());
                }
            }
            if missing.is_empty() {
                builder.pass(
                    "plan",
                    id,
                    title,
                    format!("{} planned files and folders are present", plan.copy_files.len()),
                );
            } else {
                let shown = missing.iter().take(4).cloned().collect::<Vec<_>>().join("; ");
                let more = if missing.len() > 4 {
                    format!("; and {} more", missing.len() - 4)
                } else {
                    String::new()
                };
                builder.fail(
                    "plan",
                    id,
                    title,
                    format!("{} planned paths are missing: {}{}", missing.len(), shown, more),
                    "Run the installer again; the installation is incomplete compared with the dry-run plan.",
                );
            }
        }
    }
}

fn file_id(relative: &str) -> String {
    format!("files.{}", relative.replace(['/', '\\', '.'], "-"))
}

fn check_files(builder: &mut Builder, install_dir: &str, fs: &FileAccess, expected_version: &str) {
    if let Some(reason) = fs.skipped_reason() {
        builder.skip("files", "files.source", "Installed files are inspected", reason);
        return;
    }
    let dir_id = "files.install-dir";
    let dir_title = "Install folder exists";
    if fs.is_dir(install_dir) {
        builder.pass("files", dir_id, dir_title, install_dir);
    } else {
        builder.fail(
            "files",
            dir_id,
            dir_title,
            format!("{install_dir} was not found"),
            "Run the installer again or pass the correct folder with --install-dir.",
        );
    }
    let required: [(&str, &str); 3] = [
        ("formularly.exe", "Formularly executable"),
        ("app/index.html", "Web application entry page"),
        ("scripts/windows/check-ole.ps1", "COM registration probe script"),
    ];
    for (relative, label) in required {
        let path = join_display(install_dir, relative);
        let id = file_id(relative);
        let title = format!("{label} ({relative})");
        if fs.is_file(&path) {
            builder.pass("files", id, title, path);
        } else {
            builder.fail(
                "files",
                id,
                title,
                format!("{path} is missing"),
                format!("Run the installer again so {relative} is installed in {install_dir}."),
            );
        }
    }
    let recommended_files: [(&str, &str); 11] = [
        ("formularly-desktop.exe", "Desktop launcher"),
        ("formularly-window.exe", "Native window host"),
        ("scripts/windows/uninstall.ps1", "Uninstall script"),
        ("scripts/windows/common.ps1", "Shared installer helpers"),
        ("scripts/windows/verify.ps1", "Verification script"),
        ("scripts/windows/install.ps1", "Installer script"),
        ("scripts/windows/install.cmd", "Installer launcher"),
        ("scripts/windows/uninstall.cmd", "Uninstaller launcher"),
        ("formularly.ico", "Application icon"),
        ("LICENSE", "Licence file"),
        ("THIRD_PARTY_NOTICES.md", "Third-party notices"),
    ];
    for (relative, label) in recommended_files {
        let path = join_display(install_dir, relative);
        let id = file_id(relative);
        let title = format!("{label} ({relative})");
        if fs.is_file(&path) {
            builder.pass("files", id, title, path);
        } else {
            builder.warn(
                "files",
                id,
                title,
                format!("{path} is missing"),
                format!("Reinstall Formularly to restore {relative}."),
            );
        }
    }
    let recommended_dirs: [(&str, &str); 3] = [
        ("data", "Application data"),
        ("office", "Office add-in files"),
        ("examples", "Example documents"),
    ];
    for (relative, label) in recommended_dirs {
        let path = join_display(install_dir, relative);
        let id = file_id(relative);
        let title = format!("{label} folder ({relative}/)");
        if fs.is_dir(&path) {
            builder.pass("files", id, title, path);
        } else {
            builder.warn(
                "files",
                id,
                title,
                format!("{path} is missing"),
                format!("Reinstall Formularly to restore the {relative} folder."),
            );
        }
    }
    let version_path = join_display(install_dir, "VERSION");
    let version_id = "files.version-marker";
    let version_title = "VERSION marker matches this build";
    match fs.read_text(&version_path) {
        Some(text) => {
            let found = text.trim();
            if found == expected_version.trim() {
                builder.pass("files", version_id, version_title, found);
            } else {
                builder.warn(
                    "files",
                    version_id,
                    version_title,
                    format!("VERSION says {found:?}, this build is {expected_version:?}"),
                    "Run the installer for this build to update the installed copy.",
                );
            }
        }
        None => {
            if fs.is_file(&version_path) {
                builder.skip("files", version_id, version_title, "VERSION file content was not provided in the snapshot");
            } else {
                builder.warn(
                    "files",
                    version_id,
                    version_title,
                    format!("{version_path} is missing"),
                    "Run the installer again so the installed copy records its version.",
                );
            }
        }
    }
}

fn shortcut_paths(scope: Scope) -> [(String, String); 2] {
    if cfg!(windows) {
        let env = |name: &str| std::env::var(name).unwrap_or_default();
        if scope == Scope::Machine {
            let program_data = env("ProgramData");
            let public = env("PUBLIC");
            [
                (
                    "start-menu".to_string(),
                    format!("{program_data}\\Microsoft\\Windows\\Start Menu\\Programs\\Formularly.lnk"),
                ),
                ("desktop".to_string(), format!("{public}\\Desktop\\Formularly.lnk")),
            ]
        } else {
            let appdata = env("APPDATA");
            let profile = env("USERPROFILE");
            [
                (
                    "start-menu".to_string(),
                    format!("{appdata}\\Microsoft\\Windows\\Start Menu\\Programs\\Formularly.lnk"),
                ),
                ("desktop".to_string(), format!("{profile}\\Desktop\\Formularly.lnk")),
            ]
        }
    } else {
        [
            ("start-menu".to_string(), "Start Menu\\Programs\\Formularly.lnk".to_string()),
            ("desktop".to_string(), "Desktop\\Formularly.lnk".to_string()),
        ]
    }
}

fn check_shortcuts(
    builder: &mut Builder,
    snapshot: Option<&Snapshot>,
    scope: Scope,
    install_dir: &str,
    fs: &FileAccess,
) {
    if fs.skipped_reason().is_some() {
        builder.skip(
            "shortcuts",
            "shortcuts.source",
            "Installed shortcuts are inspected",
            "file checks were skipped",
        );
        return;
    }
    let expected_targets = [
        normalize_command_path(&join_display(install_dir, "formularly.exe")),
        normalize_command_path(&join_display(install_dir, "formularly-desktop.exe")),
    ];
    if let Some(snapshot) = snapshot {
        if let Some(shortcuts) = &snapshot.shortcuts {
            for (location, label) in [("start-menu", "Start-menu shortcut"), ("desktop", "Desktop shortcut")] {
                let id = format!("shortcuts.{}", location.replace(' ', "-"));
                let title = format!("{label} is present and starts Formularly");
                let found = shortcuts.iter().find(|entry| {
                    let normalized = entry.location.to_ascii_lowercase().replace('_', "-");
                    normalized == location
                        || (location == "start-menu" && normalized.contains("start"))
                        || (location == "desktop" && normalized.contains("desktop"))
                });
                match found {
                    None => builder.fail(
                        "shortcuts",
                        id,
                        title,
                        format!("no {location} shortcut in the snapshot"),
                        "Run the installer again so the Start-menu and desktop shortcuts are created.",
                    ),
                    Some(entry) if !entry.exists => builder.fail(
                        "shortcuts",
                        id,
                        title,
                        format!("{} is missing", entry.path),
                        "Run the installer again so the Start-menu and desktop shortcuts are created.",
                    ),
                    Some(entry) => {
                        let target = normalize_command_path(&entry.target);
                        if target.is_empty() {
                            builder.warn(
                                "shortcuts",
                                id,
                                title,
                                format!("{} is present but its target is empty", entry.path),
                                "Recreate the shortcut with the installer so it starts Formularly.",
                            );
                        } else if expected_targets.contains(&target) {
                            if fs.skipped_reason().is_none() && !fs.is_file(&entry.target) {
                                builder.fail(
                                    "shortcuts",
                                    id,
                                    title,
                                    format!("{} starts {:?}, which does not exist", entry.path, entry.target),
                                    "Run the installer again so the shortcut starts the installed program.",
                                );
                            } else {
                                builder.pass("shortcuts", id, title, format!("{} -> {}", entry.path, entry.target));
                            }
                        } else {
                            builder.fail(
                                "shortcuts",
                                id,
                                title,
                                format!("{} starts {:?}, expected formularly.exe or formularly-desktop.exe in {install_dir}", entry.path, entry.target),
                                "Run the installer again so the shortcut starts the installed program.",
                            );
                        }
                    }
                }
            }
            return;
        }
    }
    if cfg!(windows) {
        for (location, path) in shortcut_paths(scope) {
            let id = format!("shortcuts.{}", location.replace(' ', "-"));
            let title = if location == "start-menu" { "Start-menu shortcut is present" } else { "Desktop shortcut is present" };
            if fs.is_file(&path) {
                builder.pass("shortcuts", id, title, path);
            } else {
                builder.fail(
                    "shortcuts",
                    id,
                    title,
                    format!("{path} was not found"),
                    "Run the installer again so the Start-menu and desktop shortcuts are created.",
                );
            }
        }
    } else {
        builder.skip(
            "shortcuts",
            "shortcuts.source",
            "Installed shortcuts are inspected",
            "shortcut state is only inspected from a snapshot or on Windows",
        );
    }
}

fn check_data(
    builder: &mut Builder,
    snapshot: Option<&Snapshot>,
    cli_data_dir: Option<&str>,
    data_dir: Option<String>,
) {
    let snapshot_data = snapshot.and_then(|item| item.data.as_ref());
    if let Some(data) = snapshot_data {
        let mut any = false;
        if let Some(sessions) = data.ole_sessions {
            any = true;
            if sessions == 0 {
                builder.pass("data", "data.ole-sessions", "Finished editing sessions are cleaned up", "no session folders remain in ole");
            } else {
                builder.warn(
                    "data",
                    "data.ole-sessions",
                    "Finished editing sessions are cleaned up",
                    format!("{sessions} session folder(s) remain in the ole folder"),
                    "Close Formularly and remove the stale session folders under %LOCALAPPDATA%\\Formularly\\ole.",
                );
            }
        }
        if let Some(runtime) = data.runtime {
            any = true;
            if runtime {
                builder.pass("data", "data.runtime", "Runtime state folder", "present (removed by the uninstaller)");
            } else {
                builder.skip("data", "data.runtime", "Runtime state folder", "not present");
            }
        }
        if let Some(certificates) = data.certificates {
            any = true;
            if certificates {
                builder.pass("data", "data.certificates", "Certificate folder", "present (removed by the uninstaller)");
            } else {
                builder.skip("data", "data.certificates", "Certificate folder", "not present (created when HTTPS is used)");
            }
        }
        if !any {
            builder.skip("data", "data.source", "Per-user data folders are inspected", "the snapshot has no data state");
        }
        return;
    }
    let Some(dir) = cli_data_dir.map(str::to_string).or(data_dir) else {
        builder.skip(
            "data",
            "data.source",
            "Per-user data folders are inspected",
            "no per-user data folder could be determined; pass --data-dir DIR",
        );
        return;
    };
    if !Path::new(&dir).is_dir() {
        builder.skip(
            "data",
            "data.source",
            "Per-user data folders are inspected",
            format!("no per-user data folder at {dir}"),
        );
        return;
    }
    let ole = join_display(&dir, "ole");
    let ole_path = Path::new(&ole);
    if ole_path.is_dir() {
        let sessions = std::fs::read_dir(ole_path)
            .map(|entries| entries.filter_map(Result::ok).filter(|entry| entry.path().is_dir()).count())
            .unwrap_or(0);
        if sessions == 0 {
            builder.pass("data", "data.ole-sessions", "Finished editing sessions are cleaned up", "no session folders remain in ole");
        } else {
            builder.warn(
                "data",
                "data.ole-sessions",
                "Finished editing sessions are cleaned up",
                format!("{sessions} session folder(s) remain in {ole}"),
                "Close Formularly and remove the stale session folders under %LOCALAPPDATA%\\Formularly\\ole.",
            );
        }
    } else {
        builder.skip("data", "data.ole-sessions", "Finished editing sessions are cleaned up", "the ole folder is not present");
    }
    let runtime = join_display(&dir, "runtime");
    if Path::new(&runtime).is_dir() {
        builder.pass("data", "data.runtime", "Runtime state folder", "present (removed by the uninstaller)");
    } else {
        builder.skip("data", "data.runtime", "Runtime state folder", "not present");
    }
    let certificates = join_display(&dir, "certificates");
    if Path::new(&certificates).is_dir() {
        builder.pass("data", "data.certificates", "Certificate folder", "present (removed by the uninstaller)");
    } else {
        builder.skip("data", "data.certificates", "Certificate folder", "not present (created when HTTPS is used)");
    }
}

fn hresult_success(raw: &str) -> Option<bool> {
    let mut parts = raw.split_whitespace();
    let _name = parts.next()?;
    let code = parts.next()?;
    let code = code.strip_prefix("0x").or_else(|| code.strip_prefix("0X")).unwrap_or(code);
    let value = u32::from_str_radix(code, 16).ok()?;
    Some(value == 0)
}

fn activation_reports(value: &Value) -> Option<Vec<Value>> {
    match value {
        Value::Array(items) => Some(items.clone()),
        Value::Object(map) => {
            if let Some(items) = map.get("reports").and_then(Value::as_array) {
                Some(items.clone())
            } else {
                Some(vec![value.clone()])
            }
        }
        _ => None,
    }
}

fn check_activation(builder: &mut Builder, activation: Option<&Value>) {
    let Some(value) = activation else {
        builder.skip(
            "activation",
            "activation",
            "COM activation probe",
            "no COM activation report supplied; run scripts/windows/check-ole.ps1 -Json and pass the file with --check-ole FILE",
        );
        return;
    };
    let Some(reports) = activation_reports(value) else {
        builder.fail(
            "activation",
            "activation",
            "COM activation probe",
            "the activation report is not a JSON object or array",
            "Run scripts/windows/check-ole.ps1 -Json and pass the resulting file with --check-ole FILE.",
        );
        return;
    };
    if reports.is_empty() {
        builder.fail(
            "activation",
            "activation",
            "COM activation probe",
            "the activation report contains no entries",
            "Run scripts/windows/check-ole.ps1 -Json and pass the resulting file with --check-ole FILE.",
        );
        return;
    }
    let mut saw64 = false;
    let mut saw32 = false;
    for (index, report) in reports.iter().enumerate() {
        let Some(map) = report.as_object() else { continue };
        if let Some(error) = map.get("error").and_then(Value::as_str) {
            if !error.trim().is_empty() {
                builder.fail(
                    "activation",
                    format!("activation.report-{}", index + 1),
                    "COM activation probe",
                    error,
                    "Run check-ole.ps1 in a normal PowerShell window on Windows.",
                );
                continue;
            }
        }
        let is64 = map.get("is64BitProcess").and_then(Value::as_bool);
        match is64 {
            Some(true) => saw64 = true,
            Some(false) => saw32 = true,
            None => {}
        }
        let label = match is64 {
            Some(true) => "64".to_string(),
            Some(false) => "32".to_string(),
            None => format!("report-{}", index + 1),
        };
        let bit_text = match is64 {
            Some(true) => "64-bit process",
            Some(false) => "32-bit process",
            None => "process",
        };
        let clsid_from_progid = map.get("clsidFromProgId").and_then(Value::as_str).unwrap_or("");
        let progid_from_clsid = map.get("progIdFromClsid").and_then(Value::as_str).unwrap_or("");
        let clsid_ok = clsid_from_progid.eq_ignore_ascii_case(CLSID)
            || clsid_from_progid.eq_ignore_ascii_case(CLSID.trim_matches(['{', '}']));
        let progid_ok = progid_from_clsid.eq_ignore_ascii_case(PROG_ID);
        let lookup_id = format!("activation.{label}.lookup");
        let lookup_title = format!("ProgID and CLSID lookup in the {bit_text}");
        if clsid_ok && progid_ok {
            builder.pass(
                "activation",
                lookup_id,
                lookup_title,
                format!("CLSIDFromProgID={clsid_from_progid}, ProgIDFromCLSID={progid_from_clsid}"),
            );
        } else {
            builder.fail(
                "activation",
                lookup_id,
                lookup_title,
                format!("CLSIDFromProgID={clsid_from_progid}, ProgIDFromCLSID={progid_from_clsid}"),
                "Run the installer again and check that both registry views contain the class, then re-run check-ole.ps1.",
            );
        }
        let get_class = map.get("getClassObject").and_then(Value::as_str).unwrap_or("");
        let create = map.get("createInstance").and_then(Value::as_str).unwrap_or("");
        let activation_id = format!("activation.{label}.activation");
        let activation_title = format!("CoGetClassObject and CoCreateInstance in the {bit_text}");
        if get_class.trim().is_empty() && create.trim().is_empty() {
            builder.skip(
                "activation",
                activation_id,
                activation_title,
                "lookup only (NoLaunch) - activation was not called",
            );
            continue;
        }
        let mut failures = Vec::new();
        let mut successes = Vec::new();
        if !get_class.trim().is_empty() {
            match hresult_success(get_class) {
                Some(true) => successes.push(get_class.trim().to_string()),
                Some(false) => failures.push(get_class.trim().to_string()),
                None => failures.push(format!("unrecognised result {get_class:?}")),
            }
        }
        if !create.trim().is_empty() {
            match hresult_success(create) {
                Some(true) => successes.push(create.trim().to_string()),
                Some(false) => failures.push(create.trim().to_string()),
                None => failures.push(format!("unrecognised result {create:?}")),
            }
        }
        if failures.is_empty() {
            builder.pass("activation", activation_id, activation_title, successes.join("; "));
        } else {
            builder.fail(
                "activation",
                activation_id,
                activation_title,
                failures.join("; "),
                "Check that the class is registered machine-wide for both registry views, that formularly.exe exists at the registered path, and run check-ole.ps1 from a normal PowerShell window.",
            );
        }
    }
    if reports.iter().any(|item| item.as_object().is_some_and(|map| map.get("error").is_none() || map.get("error").and_then(Value::as_str).unwrap_or("").is_empty())) {
        if saw64 && !saw32 {
            builder.warn(
                "activation",
                "activation.32-bit",
                "32-bit COM activation probe",
                "the report has no 32-bit probe",
                "Run check-ole.ps1 from 64-bit PowerShell without -Child so it repeats the probe in 32-bit PowerShell on 64-bit Windows.",
            );
        } else if saw32 && !saw64 {
            builder.warn(
                "activation",
                "activation.64-bit",
                "64-bit COM activation probe",
                "the report has no 64-bit probe",
                "Run check-ole.ps1 from 64-bit PowerShell so both the 64-bit and 32-bit views are exercised.",
            );
        }
    }
}

// ---------------------------------------------------------------------------
// Entry point
// ---------------------------------------------------------------------------

struct DoctorOptions {
    snapshot: Option<Snapshot>,
    plan: Option<Snapshot>,
    check_ole: Option<Value>,
    cli_install_dir: Option<String>,
    cli_data_dir: Option<String>,
    cli_scope: Option<String>,
    expected_version: String,
    skip_files: bool,
    skip_registry: bool,
}

fn parse_scope_text(text: &str) -> CliResult<Option<Scope>> {
    let trimmed = text.trim();
    if trimmed.eq_ignore_ascii_case("auto") {
        return Ok(None);
    }
    Scope::parse(trimmed).map(Some).ok_or_else(|| {
        CliError::usage(format!(
            "doctor: --scope must be auto, machine or user, got {text:?}"
        ))
    })
}

fn resolve_scope(
    cli_scope: Option<Scope>,
    snapshot: Option<&Snapshot>,
    plan: Option<&Snapshot>,
    registry: Option<&RegistryData>,
    install_dir: Option<&str>,
) -> Scope {
    if let Some(scope) = cli_scope {
        return scope;
    }
    for source in [snapshot, plan].into_iter().flatten() {
        if let Some(text) = &source.scope {
            if let Some(scope) = Scope::parse(text) {
                return scope;
            }
            if text.eq_ignore_ascii_case("both") {
                return Scope::Machine;
            }
        }
    }
    if let Some(registry) = registry {
        let machine = registry.scope_registered("HKLM");
        let user = registry.scope_registered("HKCU");
        if machine {
            return Scope::Machine;
        }
        if user {
            return Scope::User;
        }
    }
    if let Some(dir) = install_dir {
        let lower = dir.to_ascii_lowercase();
        if lower.contains("program files") || lower.contains("programfiles") {
            return Scope::Machine;
        }
        if lower.contains("localappdata") || lower.contains("appdata") || lower.contains("programs") {
            return Scope::User;
        }
    }
    Scope::Machine
}

fn default_install_dir(scope: Scope) -> Option<String> {
    if cfg!(windows) {
        let env = |name: &str| std::env::var(name).ok().filter(|value| !value.trim().is_empty());
        if scope == Scope::Machine {
            let base = env("ProgramFiles").or_else(|| env("ProgramW6432")).unwrap_or_else(|| "C:\\Program Files".to_string());
            Some(format!("{}\\Formularly", base.trim_end_matches('\\')))
        } else {
            let base = env("LOCALAPPDATA")?;
            Some(format!("{}\\Programs\\Formularly", base.trim_end_matches('\\')))
        }
    } else {
        None
    }
}

fn default_data_dir() -> Option<String> {
    if cfg!(windows) {
        let base = std::env::var("LOCALAPPDATA").ok().filter(|value| !value.trim().is_empty())?;
        Some(format!("{}\\Formularly", base.trim_end_matches('\\')))
    } else {
        None
    }
}

fn looks_windows_absolute(path: &str) -> bool {
    let bytes = path.as_bytes();
    (bytes.len() >= 3 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':' && (bytes[2] == b'\\' || bytes[2] == b'/'))
        || path.starts_with("\\\\")
}

fn diagnose(options: &DoctorOptions) -> CliResult<Report> {
    let mut builder = Builder::new();
    let expected_version = options.expected_version.clone();

    let registry_source;
    let registry = if options.skip_registry {
        registry_source = "skipped".to_string();
        None
    } else if let Some(snapshot) = &options.snapshot {
        if snapshot.has_registry {
            registry_source = "snapshot".to_string();
            let mut data = RegistryData::default();
            for (key, name, value) in &snapshot.registry {
                if !data.insert(key, name, value) {
                    return Err(CliError::failure(format!(
                        "snapshot: unsupported registry key {key:?}"
                    )));
                }
            }
            Some(data)
        } else {
            registry_source = "unavailable".to_string();
            None
        }
    } else if options.plan.is_some() && cfg!(windows) {
        registry_source = "live".to_string();
        Some(read_live_registry())
    } else if cfg!(windows) {
        registry_source = "live".to_string();
        Some(read_live_registry())
    } else {
        registry_source = "unavailable".to_string();
        None
    };

    let cli_scope = match &options.cli_scope {
        Some(text) => parse_scope_text(text)?,
        None => None,
    };

    // Resolve the installation folder before the scope so the folder can
    // provide the default scope when nothing else does.
    let mut install_dir = options
        .cli_install_dir
        .clone()
        .or_else(|| options.snapshot.as_ref().and_then(|item| item.install_dir.clone()))
        .or_else(|| options.plan.as_ref().and_then(|item| item.install_dir.clone()))
        .or_else(|| {
            options
                .plan
                .as_ref()
                .and_then(|item| item.executable.as_deref())
                .and_then(|exe| exe.rsplit_once(['\\', '/']).map(|(dir, _)| dir.to_string()))
        });
    let scope = resolve_scope(
        cli_scope,
        options.snapshot.as_ref(),
        options.plan.as_ref(),
        registry.as_ref(),
        install_dir.as_deref(),
    );
    if install_dir.is_none() {
        install_dir = default_install_dir(scope);
    }
    let install_dir = install_dir.unwrap_or_else(|| {
        if scope == Scope::Machine {
            "C:\\Program Files\\Formularly".to_string()
        } else {
            "%LOCALAPPDATA%\\Programs\\Formularly".to_string()
        }
    });
    let exe_display = join_display(&install_dir, "formularly.exe");

    let file_access = if options.skip_files {
        FileAccess::Skipped("file checks were skipped")
    } else if let Some(snapshot) = &options.snapshot {
        if let Some(files) = &snapshot.files {
            FileAccess::Virtual(files.clone())
        } else if !cfg!(windows)
            && options.cli_install_dir.is_none()
            && looks_windows_absolute(&install_dir)
        {
            FileAccess::Skipped("the snapshot has no file state and the install folder is a Windows path; pass --install-dir with a local folder")
        } else {
            FileAccess::Live
        }
    } else if !cfg!(windows)
        && options.cli_install_dir.is_none()
        && options.plan.is_some()
        && looks_windows_absolute(&install_dir)
    {
        FileAccess::Skipped("no local install folder was given; pass --install-dir with a folder to inspect")
    } else if !cfg!(windows) && options.cli_install_dir.is_none() && options.plan.is_none() {
        return Err(CliError::usage(
            "doctor inspects a Windows installation; pass --snapshot FILE, --plan FILE or --install-dir DIR on this system",
        ));
    } else {
        FileAccess::Live
    };

    match &registry {
        Some(data) => check_registry(&mut builder, data, scope, &install_dir, &exe_display, &expected_version, &file_access),
        None => {
            builder.skip(
                "registry",
                "registry.source",
                "Installation registry is inspected",
                if options.skip_registry {
                    "registry checks were skipped".to_string()
                } else {
                    "live registry is only available on Windows; pass --snapshot FILE or --plan FILE with registry values".to_string()
                },
            );
        }
    }

    if let Some(plan) = &options.plan {
        check_plan(&mut builder, plan, registry.as_ref(), &file_access);
    }

    check_files(&mut builder, &install_dir, &file_access, &expected_version);
    check_shortcuts(&mut builder, options.snapshot.as_ref(), scope, &install_dir, &file_access);
    let data_dir = options
        .snapshot
        .as_ref()
        .and_then(|item| item.data_dir.clone())
        .or_else(default_data_dir);
    check_data(
        &mut builder,
        options.snapshot.as_ref(),
        options.cli_data_dir.as_deref(),
        data_dir,
    );
    let activation = options
        .check_ole
        .clone()
        .or_else(|| options.snapshot.as_ref().and_then(|item| item.activation.clone()));
    check_activation(&mut builder, activation.as_ref());

    let mut counts = Counts::default();
    for check in &builder.checks {
        match check.status {
            Status::Pass => counts.pass += 1,
            Status::Fail => counts.fail += 1,
            Status::Warn => counts.warn += 1,
            Status::Skip => counts.skip += 1,
        }
    }
    let ok = counts.fail == 0;
    Ok(Report {
        version: expected_version,
        ok,
        scope: scope.label().to_string(),
        install_dir,
        registry_source,
        counts,
        checks: builder.checks,
    })
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{DOCTOR_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("doctor", args);
    let install_dir = reader.value(&["--install-dir"])?;
    let scope = reader.value(&["--scope"])?;
    let snapshot_path = reader.value(&["--snapshot"])?;
    let plan_path = reader.value(&["--plan"])?;
    let check_ole_path = reader.value(&["--check-ole"])?;
    let data_dir = reader.value(&["--data-dir"])?;
    let expect_version = reader.value(&["--expect-version"])?;
    let as_json = reader.flag(&["--json"])?;
    let skip_files = reader.flag(&["--skip-files"])?;
    let skip_registry = reader.flag(&["--skip-registry"])?;
    let positionals = reader.positionals()?;
    if let Some(first) = positionals.first() {
        return Err(CliError::usage(format!("doctor: unexpected argument: {first}")));
    }
    reader.finish()?;

    if let Some(text) = &scope {
        parse_scope_text(text)?;
    }
    let snapshot = match snapshot_path {
        Some(path) => Some(load_snapshot(&path, "snapshot")?),
        None => None,
    };
    let plan = match plan_path {
        Some(path) => Some(load_snapshot(&path, "plan")?),
        None => None,
    };
    let check_ole = match check_ole_path {
        Some(path) => Some(load_json_file(&path, "check-ole report")?),
        None => None,
    };
    let expected_version = expect_version.unwrap_or_else(|| PRODUCT_VERSION.to_string());
    let options = DoctorOptions {
        snapshot,
        plan,
        check_ole,
        cli_install_dir: install_dir,
        cli_data_dir: data_dir,
        cli_scope: scope,
        expected_version,
        skip_files,
        skip_registry,
    };
    let report = diagnose(&options)?;
    if as_json {
        println!(
            "{}",
            serde_json::to_string_pretty(&report.to_json()).unwrap_or_else(|_| "{}".to_string())
        );
    } else {
        print!("{}", report.render_text());
    }
    Ok(if report.ok { 0 } else { 1 })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn machine_snapshot(exe: &str) -> Snapshot {
        let quoted = quoted_exe(exe);
        let mut registry = Vec::new();
        for view in ["HKLM\\Software\\Classes", "HKLM\\Software\\Classes\\WOW6432Node"] {
            for (suffix, value) in core_expected_values(exe) {
                registry.push((format!("{view}\\{suffix}"), String::new(), value));
            }
            registry.push((format!("{view}\\{PROG_ID}"), String::new(), "Formularly Equation".to_string()));
        }
        registry.push((format!("HKLM\\Software\\Classes\\.eqe"), String::new(), PROG_ID.to_string()));
        registry.push((format!("HKLM\\Software\\Classes\\formularly"), String::new(), "URL:Formularly Protocol".to_string()));
        registry.push((format!("HKLM\\Software\\Classes\\formularly"), "URL Protocol".to_string(), String::new()));
        registry.push((
            format!("HKLM\\Software\\Classes\\formularly\\shell\\open\\command"),
            String::new(),
            format!("{quoted} \"%1\""),
        ));
        let arp = "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Formularly";
        for (name, value) in [
            ("DisplayName", "Formularly"),
            ("DisplayVersion", PRODUCT_VERSION),
            ("Publisher", "Formularly"),
            ("InstallLocation", "C:\\Program Files\\Formularly"),
            ("DisplayIcon", &format!("{exe},0")),
            (
                "UninstallString",
                "powershell -NoProfile -ExecutionPolicy Bypass -File \"C:\\Program Files\\Formularly\\scripts\\windows\\uninstall.ps1\" -MachineWide",
            ),
            ("NoModify", "1"),
            ("NoRepair", "1"),
        ] {
            registry.push((arp.to_string(), name.to_string(), value.to_string()));
        }

        let mut files = BTreeMap::new();
        for relative in [
            "formularly.exe",
            "formularly-desktop.exe",
            "formularly-window.exe",
            "app/index.html",
            "scripts/windows/check-ole.ps1",
            "scripts/windows/uninstall.ps1",
            "scripts/windows/common.ps1",
            "scripts/windows/verify.ps1",
            "scripts/windows/install.ps1",
            "scripts/windows/install.cmd",
            "scripts/windows/uninstall.cmd",
            "formularly.ico",
            "LICENSE",
            "THIRD_PARTY_NOTICES.md",
        ] {
            files.insert(
                normalize_win_path(&join_display("C:\\Program Files\\Formularly", relative)),
                VirtualEntry { kind: EntryKind::File, content: None },
            );
        }
        for directory in ["data", "office", "examples"] {
            files.insert(
                normalize_win_path(&join_display("C:\\Program Files\\Formularly", directory)),
                VirtualEntry { kind: EntryKind::Dir, content: None },
            );
        }
        files.insert(
            normalize_win_path("C:\\Program Files\\Formularly\\VERSION"),
            VirtualEntry { kind: EntryKind::File, content: Some(format!("{PRODUCT_VERSION}\r\n")) },
        );
        Snapshot {
            registry,
            install_dir: Some("C:\\Program Files\\Formularly".to_string()),
            executable: Some(exe.to_string()),
            version: Some(PRODUCT_VERSION.to_string()),
            scope: Some("machine".to_string()),
            data_dir: None,
            files: Some(files),
            shortcuts: Some(vec![
                ShortcutState {
                    location: "start-menu".to_string(),
                    path: "C:\\ProgramData\\Microsoft\\Windows\\Start Menu\\Programs\\Formularly.lnk".to_string(),
                    target: exe.to_string(),
                    exists: true,
                },
                ShortcutState {
                    location: "desktop".to_string(),
                    path: "C:\\Users\\Public\\Desktop\\Formularly.lnk".to_string(),
                    target: exe.to_string(),
                    exists: true,
                },
            ]),
            activation: Some(json!([
                {
                    "process": "powershell",
                    "is64BitProcess": true,
                    "clsidFromProgId": CLSID,
                    "progIdFromClsid": PROG_ID,
                    "getClassObject": "CoGetClassObject 00000000 12",
                    "createInstance": "CoCreateInstance 00000000 14"
                },
                {
                    "process": "powershell",
                    "is64BitProcess": false,
                    "clsidFromProgId": CLSID,
                    "progIdFromClsid": PROG_ID,
                    "getClassObject": "CoGetClassObject 00000000 20",
                    "createInstance": "CoCreateInstance 00000000 22"
                }
            ])),
            data: Some(DataSnapshot {
                ole_sessions: Some(0),
                runtime: Some(true),
                certificates: Some(true),
            }),
            copy_files: Vec::new(),
            has_registry: true,
        }
    }

    fn options_for(snapshot: Snapshot) -> DoctorOptions {
        DoctorOptions {
            snapshot: Some(snapshot),
            plan: None,
            check_ole: None,
            cli_install_dir: None,
            cli_data_dir: None,
            cli_scope: None,
            expected_version: PRODUCT_VERSION.to_string(),
            skip_files: false,
            skip_registry: false,
        }
    }

    #[test]
    fn canonicalizes_registry_keys_and_default_names() {
        assert_eq!(
            canonical_registry_key("HKLM:\\Software\\Classes\\Formularly.Equation").as_deref(),
            Some("HKLM\\Software\\Classes\\Formularly.Equation")
        );
        assert_eq!(
            canonical_registry_key("Registry::HKEY_CURRENT_USER\\Software//Classes\\.eqe").as_deref(),
            Some("HKCU\\Software\\Classes\\.eqe")
        );
        assert_eq!(
            canonical_registry_key("hkey_local_machine/software/classes/formularly/").as_deref(),
            Some("HKLM\\software\\classes\\formularly")
        );
        assert_eq!(canonical_registry_key("HKEY_USERS\\Software"), None);
        assert_eq!(canonical_registry_name("(default)"), "");
        assert_eq!(canonical_registry_name("DisplayName"), "DisplayName");
    }

    #[test]
    fn parses_reg_query_output_with_views_and_types() {
        let text = "\r\nHKEY_LOCAL_MACHINE\\Software\\Classes\\CLSID\\{14209B92-0A1B-571E-AF61-84383679BB38}\r\n    (Default)    REG_SZ    Formularly Equation\r\n\r\nHKEY_LOCAL_MACHINE\\Software\\Classes\\CLSID\\{14209B92-0A1B-571E-AF61-84383679BB38}\\LocalServer32\r\n    (Default)    REG_SZ    \"C:\\Program Files\\Formularly\\formularly.exe\"\r\n\r\nHKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Formularly\r\n    DisplayName    REG_SZ    Formularly\r\n    NoModify    REG_DWORD    0x1\r\n    Empty    REG_SZ    \r\n";
        let mut data = RegistryData::default();
        let count = parse_reg_query_output(text, &mut data);
        assert!(count >= 5, "parsed {count}");
        assert_eq!(
            data.get(
                "HKLM\\Software\\Classes\\CLSID\\{14209B92-0A1B-571E-AF61-84383679BB38}",
                ""
            ),
            Some("Formularly Equation")
        );
        assert_eq!(
            data.get(
                "HKLM\\Software\\Classes\\CLSID\\{14209B92-0A1B-571E-AF61-84383679BB38}\\LocalServer32",
                "(default)"
            ),
            Some("\"C:\\Program Files\\Formularly\\formularly.exe\"")
        );
        assert_eq!(
            data.get("HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Formularly", "NoModify"),
            Some("1")
        );
        assert_eq!(
            data.get("HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Formularly", "Empty"),
            Some("")
        );
    }

    #[test]
    fn extracts_local_server_path_with_and_without_quotes() {
        assert_eq!(
            local_server_path("\"C:\\Program Files\\Formularly\\formularly.exe\""),
            "C:\\Program Files\\Formularly\\formularly.exe"
        );
        assert_eq!(
            local_server_path("\"C:\\Program Files\\Formularly\\formularly.exe\" /Embedding"),
            "C:\\Program Files\\Formularly\\formularly.exe"
        );
        assert_eq!(local_server_path("C:\\Formularly\\formularly.exe"), "C:\\Formularly\\formularly.exe");
    }

    #[test]
    fn parses_hresult_values() {
        assert_eq!(hresult_success("CoCreateInstance 00000000 14"), Some(true));
        assert_eq!(hresult_success("CoCreateInstance 0 14"), Some(true));
        assert_eq!(hresult_success("CoCreateInstance 80040154 2"), Some(false));
        assert_eq!(hresult_success("nonsense"), None);
    }

    #[test]
    fn healthy_machine_snapshot_passes() {
        let snapshot = machine_snapshot("C:\\Program Files\\Formularly\\formularly.exe");
        let report = diagnose(&options_for(snapshot)).expect("report");
        assert!(report.ok, "failures: {:?}", report.checks.iter().filter(|c| c.status == Status::Fail).collect::<Vec<_>>());
        assert_eq!(report.counts.fail, 0);
        assert_eq!(report.scope, "machine");
        assert!(report.counts.pass >= 25);
        assert!(report.checks.iter().any(|check| check.id == "registry.machine.classes.64" && check.status == Status::Pass));
        assert!(report.checks.iter().any(|check| check.id == "registry.machine.classes.32" && check.status == Status::Pass));
        assert!(report.checks.iter().any(|check| check.id == "activation.64.activation" && check.status == Status::Pass));
    }

    /// Windows Installer files the Installed apps entry under the product code,
    /// starts the uninstall through msiexec and points the icon at its own copy.
    #[test]
    fn msi_installation_entry_under_the_product_code_passes() {
        let mut snapshot = machine_snapshot("C:\\Program Files\\Formularly\\formularly.exe");
        let product = "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{BB259911-8032-5670-8C5E-4C5F34D35B7F}";
        for (key, name, value) in snapshot.registry.iter_mut() {
            if key.ends_with("Uninstall\\Formularly") {
                *key = product.to_string();
                match name.as_str() {
                    "UninstallString" => *value = "MsiExec.exe /X{BB259911-8032-5670-8C5E-4C5F34D35B7F}".to_string(),
                    "DisplayIcon" => {
                        *value = "C:\\Windows\\Installer\\{BB259911-8032-5670-8C5E-4C5F34D35B7F}\\Formularly.ico".to_string()
                    }
                    _ => {}
                }
            }
        }
        // Measured on Windows 11: an MSI entry has no DisplayIcon at all.
        let without_icon: Vec<_> = snapshot
            .registry
            .iter()
            .filter(|(key, name, _)| !(key.as_str() == product && name == "DisplayIcon"))
            .cloned()
            .collect();
        let mut no_icon = snapshot.clone();
        no_icon.registry = without_icon;
        let report = diagnose(&options_for(no_icon)).expect("report");
        let entry = report.checks.iter().find(|check| check.id == "registry.machine.uninstall-entry").expect("entry check");
        assert_eq!(entry.status, Status::Pass, "MSI entry without DisplayIcon: {entry:?}");
        // Another product's entry must not be taken for Formularly.
        snapshot.registry.push((
            "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Other".to_string(),
            "DisplayName".to_string(),
            "Other product".to_string(),
        ));
        let report = diagnose(&options_for(snapshot)).expect("report");
        let entry = report.checks.iter().find(|check| check.id == "registry.machine.uninstall-entry").expect("entry check");
        assert_eq!(entry.status, Status::Pass, "{entry:?}");
        let protocol = report.checks.iter().find(|check| check.id == "registry.machine.protocol").expect("protocol check");
        assert_eq!(protocol.status, Status::Pass, "{protocol:?}");
        assert!(report.ok, "failures: {:?}", report.checks.iter().filter(|c| c.status == Status::Fail).collect::<Vec<_>>());
    }

    #[test]
    fn missing_32_bit_view_and_bad_local_server_fail() {
        let exe = "C:\\Program Files\\Formularly\\formularly.exe";
        let mut snapshot = machine_snapshot(exe);
        snapshot.registry.retain(|(key, _, _)| !key.contains("WOW6432Node"));
        let local_server = "HKLM\\Software\\Classes\\CLSID\\{14209B92-0A1B-571E-AF61-84383679BB38}\\LocalServer32";
        for (key, name, value) in snapshot.registry.iter_mut() {
            if key == local_server && name.is_empty() {
                *value = "\"C:\\Old\\formularly.exe\"".to_string();
            }
        }
        let report = diagnose(&options_for(snapshot)).expect("report");
        assert!(!report.ok);
        assert!(report.checks.iter().any(|check| check.id == "registry.machine.classes.32" && check.status == Status::Fail));
        assert!(report.checks.iter().any(|check| check.id == "registry.machine.local-server32" && check.status == Status::Fail));
    }

    #[test]
    fn missing_probe_script_and_shortcut_and_bad_activation_are_reported() {
        let mut snapshot = machine_snapshot("C:\\Program Files\\Formularly\\formularly.exe");
        snapshot
            .files
            .as_mut()
            .unwrap()
            .retain(|path, _| !path.contains("check-ole"));
        snapshot.shortcuts.as_mut().unwrap().retain(|entry| entry.location != "desktop");
        snapshot.activation = Some(json!([{
            "process": "powershell",
            "is64BitProcess": true,
            "clsidFromProgId": CLSID,
            "progIdFromClsid": PROG_ID,
            "getClassObject": "CoGetClassObject 80040154 5",
            "createInstance": "CoCreateInstance 80040154 6"
        }]));
        snapshot.data = Some(DataSnapshot {
            ole_sessions: Some(3),
            runtime: Some(true),
            certificates: Some(false),
        });
        let report = diagnose(&options_for(snapshot)).expect("report");
        assert!(!report.ok);
        assert!(report.checks.iter().any(|check| check.id == "files.scripts-windows-check-ole-ps1" && check.status == Status::Fail));
        assert!(report.checks.iter().any(|check| check.id == "shortcuts.desktop" && check.status == Status::Fail));
        assert!(report.checks.iter().any(|check| check.id == "activation.64.activation" && check.status == Status::Fail));
        assert!(report.checks.iter().any(|check| check.id == "data.ole-sessions" && check.status == Status::Warn));
        assert!(report.checks.iter().any(|check| check.id == "activation.32-bit" && check.status == Status::Warn));
    }

    #[test]
    fn per_user_residue_is_a_warning_for_machine_scope() {
        let mut snapshot = machine_snapshot("C:\\Program Files\\Formularly\\formularly.exe");
        snapshot.registry.push((
            "HKCU:\\Software\\Classes\\Formularly.Equation".to_string(),
            String::new(),
            "Formularly Equation".to_string(),
        ));
        let report = diagnose(&options_for(snapshot)).expect("report");
        assert!(report.ok);
        assert!(report.checks.iter().any(|check| check.id == "registry.other-scope" && check.status == Status::Warn));
    }

    #[test]
    fn plan_comparison_reports_mismatches_and_missing_files() {
        let exe = "C:\\Program Files\\Formularly\\formularly.exe";
        let snapshot = machine_snapshot(exe);
        let mut plan = machine_snapshot(exe);
        plan.registry = plan
            .registry
            .into_iter()
            .filter(|(key, _, _)| key.ends_with(".eqe") || key.ends_with("formularly"))
            .collect();
        plan.registry.push((
            "HKLM:\\Software\\Classes\\.eqe".to_string(),
            String::new(),
            "Formularly.Equation".to_string(),
        ));
        plan.copy_files = vec![
            CopyEntry {
                to: "C:\\Program Files\\Formularly\\formularly.exe".to_string(),
                kind: "executable".to_string(),
            },
            CopyEntry {
                to: "C:\\Program Files\\Formularly\\app".to_string(),
                kind: "directory".to_string(),
            },
            CopyEntry {
                to: "C:\\Program Files\\Formularly\\missing.txt".to_string(),
                kind: "file".to_string(),
            },
        ];
        let mut options = options_for(snapshot);
        options.plan = Some(plan);
        let report = diagnose(&options).expect("report");
        assert!(!report.ok);
        assert!(report.checks.iter().any(|check| check.id == "plan.registry" && check.status == Status::Pass));
        assert!(report.checks.iter().any(|check| check.id == "plan.files" && check.status == Status::Fail));
    }

    #[test]
    fn snapshot_parser_accepts_plan_shapes_and_virtual_files() {
        let value = json!({
            "scope": "machine",
            "installDir": "C:\\Program Files\\Formularly",
            "version": "0.4.1.0",
            "registry": [
                {"Key": "HKLM:\\Software\\Classes\\.eqe", "Name": "", "Value": "Formularly.Equation"}
            ],
            "files": [
                {"Path": "C:\\Program Files\\Formularly\\formularly.exe", "Exists": true},
                {"Path": "C:\\Program Files\\Formularly\\app\\index.html", "Kind": "file", "Content": "<html>"},
                {"Path": "C:\\Program Files\\Formularly\\data", "Kind": "directory"}
            ],
            "shortcuts": [
                {"Location": "start-menu", "Name": "Formularly.lnk", "Target": "C:\\Program Files\\Formularly\\formularly.exe"}
            ],
            "data": {"oleSessions": 0, "runtime": true, "certificates": false}
        });
        let snapshot = parse_snapshot_value(&value, "test").expect("snapshot");
        assert!(snapshot.has_registry);
        assert_eq!(snapshot.registry.len(), 1);
        assert_eq!(snapshot.scope.as_deref(), Some("machine"));
        assert_eq!(snapshot.install_dir.as_deref(), Some("C:\\Program Files\\Formularly"));
        assert_eq!(snapshot.version.as_deref(), Some("0.4.1.0"));
        let files = snapshot.files.expect("files");
        assert!(files.contains_key(&normalize_win_path("C:\\Program Files\\Formularly\\formularly.exe")));
        assert_eq!(snapshot.shortcuts.expect("shortcuts").len(), 1);
        assert_eq!(snapshot.data.expect("data").ole_sessions, Some(0));
    }

    #[test]
    fn snapshot_parser_reads_plan_copy_entries_without_treating_them_as_state() {
        let value = json!({
            "product": "Formularly",
            "scope": "machine",
            "installDir": "C:\\Program Files\\Formularly",
            "files": [
                {"From": "target\\formularly.exe", "To": "C:\\Program Files\\Formularly\\formularly.exe", "Kind": "executable"},
                {"From": "app", "To": "C:\\Program Files\\Formularly\\app", "Kind": "directory"}
            ],
            "registry": []
        });
        let snapshot = parse_snapshot_value(&value, "plan").expect("plan");
        assert!(snapshot.files.is_none());
        assert_eq!(snapshot.copy_files.len(), 2);
        assert_eq!(snapshot.copy_files[0].kind, "executable");
    }

    #[test]
    fn per_user_snapshot_uses_hkcu_and_localappdata() {
        let exe = "C:\\Users\\A User\\AppData\\Local\\Programs\\Formularly\\formularly.exe";
        let mut snapshot = machine_snapshot(exe);
        snapshot.scope = Some("per-user".to_string());
        snapshot.install_dir = Some("C:\\Users\\A User\\AppData\\Local\\Programs\\Formularly".to_string());
        snapshot.registry = snapshot
            .registry
            .into_iter()
            .map(|(key, name, value)| {
                let key = key.replace("HKLM\\", "HKCU\\");
                (key, name, value)
            })
            .collect();
        let base_dir = "C:\\Users\\A User\\AppData\\Local\\Programs\\Formularly";
        for (key, name, value) in snapshot.registry.iter_mut() {
            if key.ends_with("Uninstall\\Formularly") {
                match name.as_str() {
                    "InstallLocation" => *value = base_dir.to_string(),
                    "DisplayIcon" => *value = format!("{exe},0"),
                    "UninstallString" => {
                        *value = format!(
                            "powershell -NoProfile -ExecutionPolicy Bypass -File \"{base_dir}\\scripts\\windows\\uninstall.ps1\""
                        )
                    }
                    _ => {}
                }
            }
        }
        let mut files = BTreeMap::new();
        let base = "C:\\Users\\A User\\AppData\\Local\\Programs\\Formularly";
        for relative in [
            "formularly.exe",
            "formularly-desktop.exe",
            "formularly-window.exe",
            "app/index.html",
            "scripts/windows/check-ole.ps1",
            "scripts/windows/uninstall.ps1",
            "scripts/windows/common.ps1",
            "scripts/windows/verify.ps1",
            "scripts/windows/install.ps1",
            "scripts/windows/install.cmd",
            "scripts/windows/uninstall.cmd",
            "formularly.ico",
            "LICENSE",
            "THIRD_PARTY_NOTICES.md",
            "VERSION",
        ] {
            files.insert(
                normalize_win_path(&join_display(base, relative)),
                VirtualEntry {
                    kind: EntryKind::File,
                    content: if relative == "VERSION" { Some(format!("{PRODUCT_VERSION}\r\n")) } else { None },
                },
            );
        }
        for directory in ["data", "office", "examples"] {
            files.insert(
                normalize_win_path(&join_display(base, directory)),
                VirtualEntry { kind: EntryKind::Dir, content: None },
            );
        }
        snapshot.files = Some(files);
        snapshot.shortcuts = Some(vec![
            ShortcutState {
                location: "start-menu".to_string(),
                path: "C:\\Users\\A User\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\Formularly.lnk".to_string(),
                target: exe.to_string(),
                exists: true,
            },
            ShortcutState {
                location: "desktop".to_string(),
                path: "C:\\Users\\A User\\Desktop\\Formularly.lnk".to_string(),
                target: exe.to_string(),
                exists: true,
            },
        ]);
        let report = diagnose(&options_for(snapshot)).expect("report");
        assert!(report.ok, "failures: {:?}", report.checks.iter().filter(|check| check.status == Status::Fail).collect::<Vec<_>>());
        assert_eq!(report.scope, "per-user");
        assert!(report.checks.iter().any(|check| check.id == "registry.per-user.classes.64" && check.status == Status::Pass));
    }

    #[test]
    fn json_text_decoding_accepts_utf8_and_utf16_with_byte_order_marks() {
        let text = "{\"ok\":true,\"name\":\"\u{2207} \u{1F600}\"}";
        assert_eq!(decode_json_text(text.as_bytes()).unwrap(), text);

        let mut utf8_bom = vec![0xEF, 0xBB, 0xBF];
        utf8_bom.extend_from_slice(text.as_bytes());
        assert_eq!(decode_json_text(&utf8_bom).unwrap(), text);

        let mut little_endian = vec![0xFF, 0xFE];
        for unit in text.encode_utf16() {
            little_endian.extend_from_slice(&unit.to_le_bytes());
        }
        assert_eq!(decode_json_text(&little_endian).unwrap(), text);

        let mut big_endian = vec![0xFE, 0xFF];
        for unit in text.encode_utf16() {
            big_endian.extend_from_slice(&unit.to_be_bytes());
        }
        assert_eq!(decode_json_text(&big_endian).unwrap(), text);

        let error = decode_json_text(&[0x7B, 0xFF]).unwrap_err();
        assert!(error.contains("UTF-8") && error.contains("UTF-16"), "{error}");
        let error = decode_json_text(&[0xFF, 0xFE, 0x7B]).unwrap_err();
        assert!(error.contains("odd"), "{error}");
        let error = decode_json_text(&[0xFF, 0xFE, 0x00, 0xD8]).unwrap_err();
        assert!(error.contains("UTF-16"), "{error}");
        let error = decode_json_text(&[0xFF, 0xFE, 0x00, 0x00]).unwrap_err();
        assert!(error.contains("UTF-32"), "{error}");
    }

    #[test]
    fn text_and_json_render_the_same_counts() {
        let snapshot = machine_snapshot("C:\\Program Files\\Formularly\\formularly.exe");
        let report = diagnose(&options_for(snapshot)).expect("report");
        let json = report.to_json();
        assert_eq!(json["ok"], true);
        assert_eq!(json["counts"]["fail"], 0);
        assert_eq!(json["checks"].as_array().unwrap().len(), report.checks.len());
        let text = report.render_text();
        assert!(text.contains("[PASS] registry.machine.classes.64"));
        assert!(text.contains("0 failed"));
    }
}
