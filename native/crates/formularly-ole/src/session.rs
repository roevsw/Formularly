//! Hand-off contract between the OLE server and the Formularly editor.
//!
//! When the user opens an embedded equation, the server writes a small private
//! session directory:
//!
//! * `request.json` — the equation payload, its geometry, the preview picture
//!   file name, the open mode and the container names;
//! * `preview.bin` — the current preview picture bytes (when present);
//! * `equation.eqe` — the equation as an editor document the application opens.
//!
//! The application writes `result.json` into the same directory when the user
//! saves or cancels:
//!
//! * `{"status": "saved", "equation": { … }, "previewFile": "result-preview.bin"}`
//! * `{"status": "cancelled"}` or `{"status": "unchanged"}`.
//!
//! The server then updates the object (new payload, new picture, revision
//! advanced) and Word or PowerPoint asks for the streams on save.

use crate::document::{sha256_hex, EquationDocument};
use crate::protocol::{
    default_open_mode, open_mode_from_settings_json, OpenMode, PreviewKind, FORMAT_VERSION, SESSION_FORMAT,
    SESSION_VERSION,
};
use serde_json::{json, Map, Value};
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// File name of the request document.
pub const REQUEST_FILE: &str = "request.json";
/// File name of the result document written by the editor.
pub const RESULT_FILE: &str = "result.json";
/// File name of the preview picture in the request.
pub const PREVIEW_FILE: &str = "preview.bin";
/// File name of the `.eqe` document the application opens.
pub const EQUATION_FILE: &str = "equation.eqe";
/// Default file name for the updated preview picture in the result.
pub const RESULT_PREVIEW_FILE: &str = "result-preview.bin";
/// Default file name for the Windows metafile rendering of the updated
/// preview, read by containers that cache `CF_METAFILEPICT`.
pub const RESULT_PREVIEW_WMF_FILE: &str = "result-preview.wmf";

static SESSION_COUNTER: AtomicU64 = AtomicU64::new(0);

/// One request to present an equation in the editor.
#[derive(Debug, Clone, PartialEq)]
pub struct EditRequest {
    pub equation_id: String,
    pub rev: u64,
    pub kind: String,
    pub payload_json: String,
    pub preview: Option<Vec<u8>>,
    pub preview_kind: PreviewKind,
    pub mode: OpenMode,
    pub width_pt: Option<f64>,
    pub height_pt: Option<f64>,
    pub baseline_pt: Option<f64>,
    pub container_app: Option<String>,
    pub container_obj: Option<String>,
}

impl EditRequest {
    /// Build a request from the current document.
    pub fn from_document(document: &EquationDocument, mode: OpenMode) -> Self {
        Self {
            equation_id: document.id().to_string(),
            rev: document.rev(),
            kind: document.kind().to_string(),
            payload_json: document.canonical_json(),
            preview: document.preview().map(|bytes| bytes.to_vec()),
            preview_kind: document.preview_kind().unwrap_or(PreviewKind::Unknown),
            mode,
            width_pt: document.width_pt(),
            height_pt: document.height_pt(),
            baseline_pt: document.baseline_pt(),
            container_app: None,
            container_obj: None,
        }
    }

    /// The request document written to `request.json`.
    pub fn to_json(&self) -> Value {
        let payload: Value = serde_json::from_str(&self.payload_json).unwrap_or(Value::Null);
        let mut root = Map::new();
        root.insert("format".to_string(), json!(SESSION_FORMAT));
        root.insert("version".to_string(), json!(SESSION_VERSION));
        root.insert("equationId".to_string(), json!(self.equation_id));
        root.insert("rev".to_string(), json!(self.rev));
        root.insert("kind".to_string(), json!(self.kind));
        root.insert("mode".to_string(), json!(self.mode.as_str()));
        root.insert("equationFile".to_string(), json!(EQUATION_FILE));
        root.insert("payload".to_string(), payload);
        if self.preview.is_some() {
            root.insert("previewFile".to_string(), json!(PREVIEW_FILE));
            root.insert("previewKind".to_string(), json!(self.preview_kind.as_str()));
            let digest = sha256_hex(self.preview.as_ref().expect("checked"));
            root.insert("previewSha256".to_string(), json!(digest));
        }
        if let Some(width) = self.width_pt {
            root.insert("widthPt".to_string(), json!(width));
        }
        if let Some(height) = self.height_pt {
            root.insert("heightPt".to_string(), json!(height));
        }
        if let Some(baseline) = self.baseline_pt {
            root.insert("baselinePt".to_string(), json!(baseline));
        }
        let mut container = Map::new();
        if let Some(app) = &self.container_app {
            container.insert("application".to_string(), json!(app));
        }
        if let Some(obj) = &self.container_obj {
            container.insert("object".to_string(), json!(obj));
        }
        if !container.is_empty() {
            root.insert("container".to_string(), Value::Object(container));
        }
        Value::Object(root)
    }

    /// Parse a `request.json` document.
    pub fn from_json(value: &Value) -> Option<EditRequest> {
        let object = value.as_object()?;
        let payload = object.get("payload")?.clone();
        let payload_json = serde_json::to_string(&payload).ok()?;
        let kind = object
            .get("kind")
            .and_then(Value::as_str)
            .unwrap_or_else(|| payload.get("kind").and_then(Value::as_str).unwrap_or("display"))
            .to_string();
        let preview_kind = object
            .get("previewKind")
            .and_then(Value::as_str)
            .and_then(PreviewKind::from_name)
            .unwrap_or(PreviewKind::Unknown);
        let container = object.get("container").and_then(Value::as_object);
        Some(EditRequest {
            equation_id: object
                .get("equationId")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string(),
            rev: object.get("rev").and_then(Value::as_u64).unwrap_or(1),
            kind,
            payload_json,
            preview: None,
            preview_kind,
            mode: object
                .get("mode")
                .and_then(Value::as_str)
                .and_then(OpenMode::parse)
                .unwrap_or_else(default_open_mode),
            width_pt: object.get("widthPt").and_then(Value::as_f64),
            height_pt: object.get("heightPt").and_then(Value::as_f64),
            baseline_pt: object.get("baselinePt").and_then(Value::as_f64),
            container_app: container
                .and_then(|c| c.get("application"))
                .and_then(Value::as_str)
                .map(|s| s.to_string()),
            container_obj: container
                .and_then(|c| c.get("object"))
                .and_then(Value::as_str)
                .map(|s| s.to_string()),
        })
    }
}

/// What the editor returned.
#[derive(Debug, Clone, PartialEq)]
pub enum EditOutcome {
    /// The equation changed: new payload and optionally a new picture, plus
    /// the optional Windows metafile rendering of that picture.
    Updated { payload: Value, preview: Option<Vec<u8>>, preview_wmf: Option<Vec<u8>> },
    /// The user closed the editor without changes.
    Unchanged,
    /// The user cancelled the edit.
    Cancelled,
    /// The editor could not be started or returned an error.
    Failed(String),
}

/// Implementation of the editor UI used by the server.
///
/// `open` is called on the server thread when a verb activates the equation.
/// `pump` processes pending platform messages while the implementation waits
/// (a no-op outside Windows) so the COM server stays responsive.
pub trait EditorHost: Send + Sync {
    fn open(&self, request: &EditRequest, pump: &mut dyn FnMut()) -> EditOutcome;

    /// Like [`open`](Self::open), but every update the user sends while the
    /// editor stays open is handed to `on_update` at once; the returned
    /// outcome is the final one when the editor closes. A host that cannot
    /// report updates while editing returns its single outcome.
    fn open_live(
        &self,
        request: &EditRequest,
        pump: &mut dyn FnMut(),
        on_update: &mut dyn FnMut(EditOutcome),
    ) -> EditOutcome {
        let _ = on_update;
        self.open(request, pump)
    }
}

/// An editor host that cannot show a user interface; used by tests and on
/// systems without the desktop application.
pub struct UnavailableHost;

impl EditorHost for UnavailableHost {
    fn open(&self, _request: &EditRequest, _pump: &mut dyn FnMut()) -> EditOutcome {
        EditOutcome::Failed("no equation editor is available".to_string())
    }
}

/// The `.eqe` editor document for a request.
pub fn equation_document_json(payload: &Value) -> Value {
    let object = payload.as_object();
    let ast = object
        .and_then(|o| o.get("ast"))
        .cloned()
        .unwrap_or_else(|| json!({}));
    let mut doc = Map::new();
    doc.insert("format".to_string(), json!("equation-editor"));
    doc.insert("version".to_string(), json!(FORMAT_VERSION));
    for key in ["id", "kind", "latex"] {
        if let Some(value) = object.and_then(|o| o.get(key)) {
            doc.insert(key.to_string(), value.clone());
        }
    }
    doc.insert("ast".to_string(), ast);
    if let Some(style) = object.and_then(|o| o.get("style")) {
        doc.insert("preferences".to_string(), style.clone());
    }
    if let Some(updated) = object.and_then(|o| o.get("updated")).and_then(Value::as_str) {
        doc.insert("savedAt".to_string(), json!(updated));
    }
    if let Some(extra) = object.and_then(|o| o.get("extra")) {
        if let Some(pending) = extra.get("pendingLatex").and_then(Value::as_str) {
            doc.insert("pendingLatex".to_string(), json!(pending));
        }
    }
    doc.insert("object".to_string(), payload.clone());
    Value::Object(doc)
}

/// Write the request files for one editing session, returning the `.eqe` path.
pub fn prepare_session(dir: &Path, request: &EditRequest) -> io::Result<PathBuf> {
    fs::create_dir_all(dir)?;
    fs::write(dir.join(REQUEST_FILE), serde_json::to_vec(&request.to_json())?)?;
    if let Some(preview) = &request.preview {
        fs::write(dir.join(PREVIEW_FILE), preview)?;
    }
    let payload: Value = serde_json::from_str(&request.payload_json).unwrap_or(Value::Null);
    let eqe = equation_document_json(&payload);
    let eqe_path = dir.join(EQUATION_FILE);
    fs::write(&eqe_path, serde_json::to_vec(&eqe)?)?;
    Ok(eqe_path)
}

fn safe_child(dir: &Path, name: &str) -> Option<PathBuf> {
    let trimmed = name.trim();
    if trimmed.is_empty()
        || trimmed.contains('/')
        || trimmed.contains('\\')
        || trimmed == ".."
        || trimmed == "."
    {
        return None;
    }
    Some(dir.join(trimmed))
}

/// Interpret a result document (`result.json` content).
pub fn parse_result_value(value: &Value, dir: &Path) -> EditOutcome {
    let Some(object) = value.as_object() else {
        return EditOutcome::Failed("result is not a JSON object".to_string());
    };
    let status = object
        .get("status")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_ascii_lowercase();
    match status.as_str() {
        "saved" | "updated" | "ok" => {
            let Some(equation) = object.get("equation") else {
                return EditOutcome::Failed("saved result has no equation".to_string());
            };
            if !equation.is_object() {
                return EditOutcome::Failed("saved equation is not an object".to_string());
            }
            let preview = match object.get("previewFile").and_then(Value::as_str) {
                Some(name) => safe_child(dir, name).and_then(|path| fs::read(path).ok()),
                None => fs::read(dir.join(RESULT_PREVIEW_FILE)).ok(),
            };
            let preview_wmf = match object.get("previewWmfFile").and_then(Value::as_str) {
                Some(name) => safe_child(dir, name).and_then(|path| fs::read(path).ok()),
                None => fs::read(dir.join(RESULT_PREVIEW_WMF_FILE)).ok(),
            };
            EditOutcome::Updated { payload: equation.clone(), preview, preview_wmf }
        }
        "cancelled" | "canceled" => EditOutcome::Cancelled,
        "unchanged" | "noop" | "closed" => EditOutcome::Unchanged,
        "failed" | "error" => EditOutcome::Failed(
            object
                .get("error")
                .and_then(Value::as_str)
                .unwrap_or("the editor reported a failure")
                .to_string(),
        ),
        other => EditOutcome::Failed(format!("unknown result status {other:?}")),
    }
}

/// Read the editor result from a session directory, or `None` when the editor
/// has not written it yet.
pub fn read_result(dir: &Path) -> Option<EditOutcome> {
    let text = match fs::read(dir.join(RESULT_FILE)) {
        Ok(bytes) => bytes,
        Err(_) => return None,
    };
    match serde_json::from_slice::<Value>(&text) {
        Ok(value) => Some(parse_result_value(&value, dir)),
        Err(error) => Some(EditOutcome::Failed(format!("result.json is not valid JSON: {error}"))),
    }
}

/// Write a result document (used by the editor and by tests).
pub fn write_result(dir: &Path, outcome: &EditOutcome) -> io::Result<()> {
    fs::create_dir_all(dir)?;
    let value = match outcome {
        EditOutcome::Updated { payload, preview, preview_wmf } => {
            let mut object = Map::new();
            object.insert("status".to_string(), json!("saved"));
            object.insert("equation".to_string(), payload.clone());
            if let Some(bytes) = preview {
                fs::write(dir.join(RESULT_PREVIEW_FILE), bytes)?;
                object.insert("previewFile".to_string(), json!(RESULT_PREVIEW_FILE));
            }
            if let Some(bytes) = preview_wmf {
                fs::write(dir.join(RESULT_PREVIEW_WMF_FILE), bytes)?;
                object.insert("previewWmfFile".to_string(), json!(RESULT_PREVIEW_WMF_FILE));
            }
            Value::Object(object)
        }
        EditOutcome::Unchanged => json!({"status": "unchanged"}),
        EditOutcome::Cancelled => json!({"status": "cancelled"}),
        EditOutcome::Failed(message) => json!({"status": "failed", "error": message}),
    };
    // Atomic replace: write next to the target then rename.
    let target = dir.join(RESULT_FILE);
    let temp = dir.join(format!("{RESULT_FILE}.tmp"));
    fs::write(&temp, serde_json::to_vec(&value)?)?;
    fs::rename(&temp, &target)
}

/// Prefix of the update documents written while the editor stays open.
pub const UPDATE_PREFIX: &str = "update-";

/// Write one update of an editing session that stays open: the editor sent a
/// changed equation and keeps editing. Every update has its own numbered
/// file (`update-<seq>.json`), so no update can replace one that has not been
/// applied yet. `seq` must grow from one update to the next.
pub fn write_update(dir: &Path, seq: u64, outcome: &EditOutcome) -> io::Result<()> {
    let EditOutcome::Updated { payload, preview, preview_wmf } = outcome else {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "only an updated equation can be sent while editing"));
    };
    fs::create_dir_all(dir)?;
    let stem = format!("{UPDATE_PREFIX}{seq:020}");
    let mut object = Map::new();
    object.insert("status".to_string(), json!("saved"));
    object.insert("equation".to_string(), payload.clone());
    if let Some(bytes) = preview {
        let name = format!("{stem}.preview");
        fs::write(dir.join(&name), bytes)?;
        object.insert("previewFile".to_string(), json!(name));
    }
    if let Some(bytes) = preview_wmf {
        let name = format!("{stem}.wmf");
        fs::write(dir.join(&name), bytes)?;
        object.insert("previewWmfFile".to_string(), json!(name));
    }
    let target = dir.join(format!("{stem}.json"));
    let temp = dir.join(format!("{stem}.json.tmp"));
    fs::write(&temp, serde_json::to_vec(&Value::Object(object))?)?;
    fs::rename(&temp, &target)
}

/// Read and remove the pending updates of a session, oldest first.
pub fn take_updates(dir: &Path) -> Vec<EditOutcome> {
    let Ok(entries) = fs::read_dir(dir) else {
        return Vec::new();
    };
    let mut names: Vec<String> = entries
        .filter_map(|entry| entry.ok())
        .map(|entry| entry.file_name().to_string_lossy().into_owned())
        .filter(|name| name.starts_with(UPDATE_PREFIX) && name.ends_with(".json"))
        .collect();
    names.sort();
    let mut outcomes = Vec::new();
    for name in names {
        let path = dir.join(&name);
        let outcome = match fs::read(&path) {
            Ok(bytes) => match serde_json::from_slice::<Value>(&bytes) {
                Ok(value) => parse_result_value(&value, dir),
                Err(error) => EditOutcome::Failed(format!("{name} is not valid JSON: {error}")),
            },
            Err(_) => continue,
        };
        let stem = name.trim_end_matches(".json");
        let _ = fs::remove_file(&path);
        let _ = fs::remove_file(dir.join(format!("{stem}.preview")));
        let _ = fs::remove_file(dir.join(format!("{stem}.wmf")));
        outcomes.push(outcome);
    }
    outcomes
}

/// Root folder for editing sessions.
pub fn default_session_root() -> PathBuf {
    if let Some(override_dir) = std::env::var_os("FORMULARLY_OLE_SESSION_DIR") {
        return PathBuf::from(override_dir);
    }
    #[cfg(windows)]
    {
        if let Some(local) = std::env::var_os("LOCALAPPDATA") {
            return PathBuf::from(local).join("Formularly").join("ole");
        }
    }
    std::env::temp_dir().join("formularly-ole")
}

/// True when a process with this identifier still exists.
fn process_alive(pid: u32) -> bool {
    if pid == 0 {
        return false;
    }
    #[cfg(windows)]
    {
        use windows::Win32::Foundation::CloseHandle;
        use windows::Win32::System::Threading::{
            GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION,
        };
        unsafe {
            match OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) {
                Ok(handle) => {
                    let mut code = 0u32;
                    let ok = GetExitCodeProcess(handle, &mut code).is_ok();
                    let _ = CloseHandle(handle);
                    !ok || code == 259
                }
                Err(_) => false,
            }
        }
    }
    #[cfg(target_os = "linux")]
    {
        Path::new(&format!("/proc/{pid}")).exists()
    }
    #[cfg(all(unix, not(target_os = "linux")))]
    {
        // macOS and the BSDs have no /proc: kill(pid, 0) checks that the
        // process exists without sending a signal. ESRCH means it is gone;
        // any other answer (including EPERM for another user's process)
        // means it still runs.
        extern "C" {
            fn kill(pid: i32, sig: i32) -> i32;
        }
        const ESRCH: i32 = 3;
        let Ok(pid) = i32::try_from(pid) else { return false };
        if unsafe { kill(pid, 0) } == 0 {
            return true;
        }
        std::io::Error::last_os_error().raw_os_error() != Some(ESRCH)
    }
    #[cfg(not(any(windows, unix)))]
    {
        true
    }
}

/// Remove session folders left by processes that no longer exist.
pub fn cleanup_stale_sessions() {
    cleanup_stale_sessions_in(&default_session_root());
}

/// Remove stale session folders below `root` without touching any other
/// directory.
pub fn cleanup_stale_sessions_in(root: &Path) {
    let Ok(entries) = fs::read_dir(root) else { return };
    let now = SystemTime::now();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().to_string();
        if !name.starts_with("session-") {
            continue;
        }
        let pid = name
            .trim_start_matches("session-")
            .split('-')
            .next()
            .and_then(|part| part.parse::<u32>().ok())
            .unwrap_or(0);
        let old = entry
            .metadata()
            .ok()
            .and_then(|meta| meta.modified().ok())
            .and_then(|modified| now.duration_since(modified).ok())
            .map(|age| age > Duration::from_secs(24 * 60 * 60))
            .unwrap_or(false);
        if !process_alive(pid) || old {
            let _ = fs::remove_dir_all(entry.path());
        }
    }
}

/// Remove the session folders that belong to the process `pid` below `root`
/// (`session-<pid>-…`). Returns how many were removed.
pub fn cleanup_sessions_of(root: &Path, pid: u32) -> usize {
    let Ok(entries) = fs::read_dir(root) else { return 0 };
    let prefix = format!("session-{pid}-");
    let mut removed = 0;
    for entry in entries.flatten() {
        if entry.file_name().to_string_lossy().starts_with(&prefix) {
            cleanup_session(&entry.path());
            if !entry.path().exists() {
                removed += 1;
            }
        }
    }
    removed
}

/// Remove this process's session folders. The OLE server calls it when it
/// shuts down: an editing session still open at that moment can no longer
/// deliver its result, and its helper process ends once the folder is gone.
pub fn cleanup_own_sessions() -> usize {
    cleanup_sessions_of(&default_session_root(), std::process::id())
}

/// Allocate a fresh private session directory below the per-user session root.
pub fn new_session_dir() -> io::Result<PathBuf> {
    new_session_dir_in(&default_session_root())
}

/// Allocate a fresh private session directory below `root`; stale sessions in
/// that same root are cleaned up first.
pub fn new_session_dir_in(root: &Path) -> io::Result<PathBuf> {
    fs::create_dir_all(root)?;
    cleanup_stale_sessions_in(root);
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let counter = SESSION_COUNTER.fetch_add(1, Ordering::Relaxed);
    let dir = root.join(format!("session-{}-{nanos}-{counter}", std::process::id()));
    fs::create_dir_all(&dir)?;
    Ok(dir)
}

/// Remove a session directory and its files.
pub fn cleanup_session(dir: &Path) {
    for _ in 0..20 {
        match fs::remove_dir_all(dir) {
            Ok(()) => return,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return,
            Err(_) => std::thread::sleep(Duration::from_millis(25)),
        }
    }
    let _ = fs::remove_dir_all(dir);
}

/// Location of the user's settings file (`settings.json`).
pub fn settings_path() -> Option<PathBuf> {
    if let Some(config) = std::env::var_os("FORMULARLY_CONFIG_DIR") {
        return Some(PathBuf::from(config).join("settings.json"));
    }
    #[cfg(windows)]
    {
        if let Some(appdata) = std::env::var_os("APPDATA") {
            return Some(PathBuf::from(appdata).join("Formularly").join("settings.json"));
        }
        return None;
    }
    #[cfg(not(windows))]
    {
        if let Some(config) = std::env::var_os("XDG_CONFIG_HOME") {
            return Some(PathBuf::from(config).join("formularly").join("settings.json"));
        }
        std::env::var_os("HOME").map(|home| {
            PathBuf::from(home).join(".config").join("formularly").join("settings.json")
        })
    }
}

/// Read the user's open mode from a settings file, falling back to the
/// platform default (separate window on Windows desktop, panel elsewhere).
pub fn read_open_mode(path: Option<&Path>) -> OpenMode {
    let Some(path) = path else {
        return default_open_mode();
    };
    match fs::read_to_string(path) {
        Ok(text) => open_mode_from_settings_json(&text),
        Err(_) => default_open_mode(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::protocol::PreviewKind;

    fn temp_dir(name: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!(
            "formularly-ole-test-{name}-{}-{nanos}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn sample_document() -> EquationDocument {
        let payload = json!({
            "format": "formularly-equation",
            "format_version": 1,
            "id": "eq_0123456789AB",
            "rev": 4,
            "kind": "inline",
            "ast": {"version": 1, "type": "math", "style": "inline", "children": []},
            "latex": "a^2 + b^2 = c^2",
            "source": "editor",
            "style": {"font_size_pt": 12},
            "updated": "2026-01-02T03:04:05Z",
            "render": {"width_pt": 80.0, "height_pt": 20.0, "baseline_pt": 6.0},
        });
        let preview = vec![0xD7, 0xCD, 0xC6, 0x9A, 9, 9, 9];
        EquationDocument::from_parts(payload, Some(preview), false).unwrap()
    }

    #[test]
    fn request_json_round_trips() {
        let doc = sample_document();
        let mut request = EditRequest::from_document(&doc, OpenMode::Window);
        request.container_app = Some("Microsoft Word".to_string());
        request.container_obj = Some("Document1".to_string());
        let value = request.to_json();
        assert_eq!(value["format"], SESSION_FORMAT);
        assert_eq!(value["version"], 1);
        assert_eq!(value["mode"], "window");
        assert_eq!(value["previewKind"], "wmf");
        assert_eq!(value["equationFile"], EQUATION_FILE);
        assert_eq!(value["previewSha256"], sha256_hex(doc.preview().unwrap()));
        assert_eq!(value["container"]["application"], "Microsoft Word");

        let parsed = EditRequest::from_json(&value).unwrap();
        assert_eq!(parsed.equation_id, "eq_0123456789AB");
        assert_eq!(parsed.rev, 4);
        assert_eq!(parsed.kind, "inline");
        assert_eq!(parsed.mode, OpenMode::Window);
        assert_eq!(parsed.preview_kind, PreviewKind::Wmf);
        assert_eq!(parsed.width_pt, Some(80.0));
        assert_eq!(parsed.height_pt, Some(20.0));
        assert_eq!(parsed.baseline_pt, Some(6.0));
        assert_eq!(parsed.container_app.as_deref(), Some("Microsoft Word"));
        let left: Value = serde_json::from_str(&parsed.payload_json).unwrap();
        let right: Value = serde_json::from_str(&request.payload_json).unwrap();
        assert_eq!(left, right);
    }

    #[test]
    fn prepare_session_writes_request_preview_and_eqe() {
        let dir = temp_dir("prepare");
        let doc = sample_document();
        let request = EditRequest::from_document(&doc, OpenMode::Panel);
        let eqe_path = prepare_session(&dir, &request).unwrap();
        assert_eq!(eqe_path, dir.join(EQUATION_FILE));
        assert_eq!(fs::read(dir.join(PREVIEW_FILE)).unwrap(), doc.preview().unwrap());
        let request_value: Value =
            serde_json::from_slice(&fs::read(dir.join(REQUEST_FILE)).unwrap()).unwrap();
        assert_eq!(request_value["equationId"], "eq_0123456789AB");
        assert_eq!(request_value["mode"], "panel");
        let eqe: Value = serde_json::from_slice(&fs::read(&eqe_path).unwrap()).unwrap();
        assert_eq!(eqe["format"], "equation-editor");
        assert_eq!(eqe["version"], 1);
        assert_eq!(eqe["id"], "eq_0123456789AB");
        assert_eq!(eqe["kind"], "inline");
        assert_eq!(eqe["latex"], "a^2 + b^2 = c^2");
        assert_eq!(eqe["preferences"], json!({"font_size_pt": 12}));
        assert_eq!(eqe["savedAt"], "2026-01-02T03:04:05Z");
        assert_eq!(eqe["ast"]["type"], "math");
        assert_eq!(eqe["object"]["render"]["width_pt"], 80.0);
        cleanup_session(&dir);
        assert!(!dir.exists());
    }

    #[test]
    fn updates_sent_while_editing_are_taken_in_order_and_removed() {
        let dir = temp_dir("updates");
        assert!(take_updates(&dir).is_empty());
        let update = |n: u32, picture: Option<Vec<u8>>| EditOutcome::Updated {
            payload: json!({"format": "formularly-equation", "format_version": 1, "id": "eq_X", "latex": format!("x={n}")}),
            preview: picture,
            preview_wmf: None,
        };
        // Written out of order on purpose: the number decides the order.
        write_update(&dir, 20, &update(2, None)).unwrap();
        write_update(&dir, 10, &update(1, Some(vec![9, 9]))).unwrap();
        write_update(&dir, 30, &update(3, None)).unwrap();
        assert!(write_update(&dir, 40, &EditOutcome::Cancelled).is_err(), "only an updated equation is an update");

        let taken = take_updates(&dir);
        assert_eq!(taken, vec![update(1, Some(vec![9, 9])), update(2, None), update(3, None)]);
        // Every update and its picture is gone; the final result is separate.
        let left: Vec<_> = fs::read_dir(&dir).unwrap().filter_map(|e| e.ok()).collect();
        assert!(left.is_empty(), "{left:?}");
        assert_eq!(read_result(&dir), None);
        assert!(take_updates(&dir).is_empty());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn result_documents_cover_every_status() {
        let dir = temp_dir("results");
        // Nothing written yet.
        assert_eq!(read_result(&dir), None);

        let payload = json!({"format": "formularly-equation", "format_version": 1, "id": "eq_X", "ast": {}});
        write_result(
            &dir,
            &EditOutcome::Updated {
                payload: payload.clone(),
                preview: Some(vec![1, 2, 3]),
                preview_wmf: Some(vec![4, 5, 6]),
            },
        )
        .unwrap();
        assert_eq!(
            read_result(&dir),
            Some(EditOutcome::Updated {
                payload: payload.clone(),
                preview: Some(vec![1, 2, 3]),
                preview_wmf: Some(vec![4, 5, 6]),
            })
        );
        let raw: Value = serde_json::from_slice(&fs::read(dir.join(RESULT_FILE)).unwrap()).unwrap();
        assert_eq!(raw["status"], "saved");
        assert_eq!(raw["previewFile"], RESULT_PREVIEW_FILE);
        assert_eq!(raw["previewWmfFile"], RESULT_PREVIEW_WMF_FILE);
        assert_eq!(fs::read(dir.join(RESULT_PREVIEW_WMF_FILE)).unwrap(), vec![4, 5, 6]);

        write_result(&dir, &EditOutcome::Cancelled).unwrap();
        assert_eq!(read_result(&dir), Some(EditOutcome::Cancelled));

        write_result(&dir, &EditOutcome::Unchanged).unwrap();
        assert_eq!(read_result(&dir), Some(EditOutcome::Unchanged));

        write_result(&dir, &EditOutcome::Failed("boom".to_string())).unwrap();
        assert_eq!(read_result(&dir), Some(EditOutcome::Failed("boom".to_string())));
        cleanup_session(&dir);
    }

    #[test]
    fn result_without_preview_file_reads_the_default_name() {
        let dir = temp_dir("default-preview");
        fs::write(dir.join(RESULT_PREVIEW_FILE), b"\x89PNG\r\n\x1a\nnew").unwrap();
        let value = json!({"status": "saved", "equation": {"ast": {}}});
        match parse_result_value(&value, &dir) {
            EditOutcome::Updated { preview, .. } => {
                assert_eq!(preview.as_deref(), Some(b"\x89PNG\r\n\x1a\nnew".as_slice()))
            }
            other => panic!("unexpected outcome {other:?}"),
        }
        // A path in previewFile is not followed outside the session directory.
        let escape = json!({"status": "saved", "equation": {"ast": {}}, "previewFile": "../outside.bin"});
        match parse_result_value(&escape, &dir) {
            EditOutcome::Updated { preview, .. } => assert_eq!(preview, None),
            other => panic!("unexpected outcome {other:?}"),
        }
        // A Windows metafile rendering is optional and read from its own name.
        fs::write(dir.join(RESULT_PREVIEW_WMF_FILE), b"wmf-bytes").unwrap();
        let with_wmf = json!({"status": "saved", "equation": {"ast": {}}});
        match parse_result_value(&with_wmf, &dir) {
            EditOutcome::Updated { preview_wmf, .. } => {
                assert_eq!(preview_wmf.as_deref(), Some(b"wmf-bytes".as_slice()))
            }
            other => panic!("unexpected outcome {other:?}"),
        }
        let escape_wmf = json!({"status": "saved", "equation": {"ast": {}}, "previewWmfFile": "../outside.wmf"});
        match parse_result_value(&escape_wmf, &dir) {
            EditOutcome::Updated { preview_wmf, .. } => assert_eq!(preview_wmf, None),
            other => panic!("unexpected outcome {other:?}"),
        }
        cleanup_session(&dir);
    }

    #[test]
    fn malformed_results_are_reported_not_ignored() {
        let dir = temp_dir("malformed");
        fs::write(dir.join(RESULT_FILE), b"not json").unwrap();
        assert!(matches!(read_result(&dir), Some(EditOutcome::Failed(_))));
        assert!(matches!(
            parse_result_value(&json!({"status": "saved"}), &dir),
            EditOutcome::Failed(_)
        ));
        assert!(matches!(
            parse_result_value(&json!({"status": "saved", "equation": 5}), &dir),
            EditOutcome::Failed(_)
        ));
        assert!(matches!(
            parse_result_value(&json!({"status": "weird"}), &dir),
            EditOutcome::Failed(_)
        ));
        assert!(matches!(
            parse_result_value(&json!([1, 2]), &dir),
            EditOutcome::Failed(_)
        ));
        cleanup_session(&dir);
    }

    #[test]
    fn open_mode_is_read_from_the_settings_file() {
        let dir = temp_dir("settings");
        let path = dir.join("settings.json");
        assert_eq!(read_open_mode(Some(&path)), default_open_mode());
        fs::write(&path, r#"{"openMode":"window"}"#).unwrap();
        assert_eq!(read_open_mode(Some(&path)), OpenMode::Window);
        fs::write(&path, r#"{"openMode":"panel"}"#).unwrap();
        assert_eq!(read_open_mode(Some(&path)), OpenMode::Panel);
        assert_eq!(read_open_mode(None), default_open_mode());
        cleanup_session(&dir);
    }

    #[test]
    fn session_directories_are_unique_and_clean() {
        let root = temp_dir("session-root");
        let stale = root.join("session-4294967290-1-0");
        let other = root.join("unrelated");
        fs::create_dir_all(&stale).unwrap();
        fs::create_dir_all(&other).unwrap();
        let first = new_session_dir_in(&root).unwrap();
        let second = new_session_dir_in(&root).unwrap();
        assert_ne!(first, second);
        assert!(first.is_dir());
        assert!(second.is_dir());
        assert!(first.starts_with(&root), "session must stay below its root: {first:?}");
        assert!(second.starts_with(&root), "session must stay below its root: {second:?}");
        // Allocating sessions below an explicit root cleans stale sessions
        // only in that root and never touches unrelated folders.
        assert!(!stale.exists(), "stale session in the test root is removed");
        assert!(other.is_dir(), "unrelated folder is kept");
        cleanup_session(&first);
        cleanup_session(&second);
        assert!(!first.exists());
        assert!(!second.exists());
        cleanup_session(&root);
    }

    #[test]
    fn only_the_given_process_sessions_are_removed() {
        let root = temp_dir("own-sessions");
        for name in ["session-4242-1-0", "session-4242-2-1", "session-777-1-0", "session-42420-1-0", "other"] {
            fs::create_dir_all(root.join(name)).unwrap();
            fs::write(root.join(name).join(REQUEST_FILE), b"{}").unwrap();
        }
        assert_eq!(cleanup_sessions_of(&root, 4242), 2);
        assert!(!root.join("session-4242-1-0").exists());
        assert!(!root.join("session-4242-2-1").exists());
        // Another process's sessions, a pid that only starts with the same
        // digits, and unrelated folders stay.
        assert!(root.join("session-777-1-0").is_dir());
        assert!(root.join("session-42420-1-0").is_dir());
        assert!(root.join("other").is_dir());
        assert_eq!(cleanup_sessions_of(&root.join("missing"), 4242), 0);
        cleanup_session(&root);
    }

    #[test]
    fn editor_document_carries_pending_latex() {
        let mut doc = sample_document();
        doc.set_pending_latex("\\frac{1}{2}");
        let eqe = equation_document_json(doc.payload());
        assert_eq!(eqe["pendingLatex"], "\\frac{1}{2}");
        assert_eq!(eqe["format"], "equation-editor");
    }

    #[test]
    fn unavailable_host_reports_a_failure() {
        let doc = sample_document();
        let request = EditRequest::from_document(&doc, OpenMode::Panel);
        let outcome = UnavailableHost.open(&request, &mut || {});
        assert!(matches!(outcome, EditOutcome::Failed(_)));
    }
}
