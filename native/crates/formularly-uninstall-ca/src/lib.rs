//! Local data cleanup for Formularly's Windows Installer package.
//!
//! The Windows Installer calls [`FormularlyRemoveData`] as a deferred,
//! impersonated DLL custom action after `RemoveFiles` in the execution script.
//! The DLL reads its CustomActionData (the installing user's local application
//! data folder, `%LOCALAPPDATA%`, and the installer's UI level), writes every
//! step to the Windows Installer log
//! with `MsiProcessMessage`, asks whether to keep the data when a user
//! interface is present, removes the three Formularly-owned folders with
//! retries, verifies the result and reports failures in plain words.
//!
//! The filesystem and message logic does not depend on Windows, so the same
//! code is unit-tested on other systems.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

pub mod close;

/// The only folders below `%LOCALAPPDATA%\Formularly` this helper removes.
pub const DATA_FOLDERS: [&str; 3] = ["ole", "runtime", "certificates"];

pub const DEFAULT_ATTEMPTS: u32 = 6;
pub const DEFAULT_RETRY_DELAY_MILLIS: u64 = 250;
pub const SILENT_UI_LEVEL: u32 = 2;
/// The return value of a Windows message box for the "No" button.
pub const DIALOG_IDNO: i32 = 7;

/// The interactive question. "No" is the only answer that removes data;
/// "Yes", "Cancel" and a closed dialog keep all three folders.
pub const QUESTION: &str = "Formularly can also remove its local data: temporary equation sessions, service state and certificates.\n\nKeep this data?\n\nYes = keep data\nNo = remove data\nCancel = keep data";

pub const FAILURE_INTRO: &str = "Formularly could not remove some of its local data:";
pub const FAILURE_OUTRO: &str = "Close Formularly and try again, or delete these folders yourself.";
pub const NOT_PRESENT_SUFFIX: &str = ": not present";
pub const REMOVED_SUFFIX: &str = ": removed (attempt ";
pub const NOT_REMOVED_SUFFIX: &str = ": NOT removed: ";
pub const SUCCESS_MESSAGE: &str = "all requested local data was removed and verified";
pub const KEPT_MESSAGE: &str = "data kept by the user";
pub const SILENT_MESSAGE: &str = "UI level 2 (silent): removing without asking";

/// The property set by the immediate type 51 action and read by the deferred
/// action as `CustomActionData`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ActionData {
    pub base: PathBuf,
    pub ui_level: u32,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Options {
    pub attempts: u32,
    pub retry_delay_millis: u64,
}

impl Default for Options {
    fn default() -> Self {
        Self {
            attempts: DEFAULT_ATTEMPTS,
            retry_delay_millis: DEFAULT_RETRY_DELAY_MILLIS,
        }
    }
}

/// The outcome of one message box or question.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Answer {
    Yes,
    No,
    Cancel,
    Other,
}

impl Answer {
    pub fn from_dialog_code(code: i32) -> Self {
        match code {
            6 => Answer::Yes,
            7 => Answer::No,
            2 => Answer::Cancel,
            _ => Answer::Other,
        }
    }

    /// Only an explicit "No" removes data; everything else keeps it.
    pub fn removes_data(self) -> bool {
        self == Answer::No
    }
}

/// The host provides the Windows Installer log, the interactive question and
/// the failure message. Tests use a recording host.
pub trait Host {
    fn log(&mut self, line: &str);
    fn ask_keep_data(&mut self, question: &str) -> i32;
    fn show_failure(&mut self, message: &str, interactive: bool);
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Failure {
    /// A data folder name (`ole`, `runtime`, `certificates`) or
    /// [`PARENT_LABEL`] for the Formularly folder itself.
    pub folder: String,
    pub path: String,
    pub reason: String,
}

pub const PARENT_LABEL: &str = "Formularly folder";

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Outcome {
    pub remove_requested: bool,
    pub kept: bool,
    pub removed_folders: Vec<String>,
    pub failures: Vec<Failure>,
    pub base_removed: bool,
    pub base_kept_with_entries: bool,
}

/// Parse `base=<folder>;ui=<level>` from CustomActionData.
pub fn parse_action_data(text: &str) -> Result<ActionData, String> {
    let trimmed = text.trim_matches(|c| c == '\0' || c == '\r' || c == '\n');
    if trimmed.is_empty() {
        return Err("the uninstall did not provide the data folder and user interface level.".to_string());
    }
    if !trimmed.starts_with("base=") {
        return Err("the uninstall data is missing the data folder.".to_string());
    }
    let (left, ui_text) = trimmed
        .rsplit_once(";ui=")
        .ok_or_else(|| "the uninstall data is missing the user interface level.".to_string())?;
    let base = left
        .strip_prefix("base=")
        .ok_or_else(|| "the uninstall data is missing the data folder.".to_string())?;
    if base.trim().is_empty() {
        return Err("the uninstall data does not name the data folder.".to_string());
    }
    let ui_level: u32 = ui_text
        .trim()
        .parse()
        .map_err(|_| format!("the uninstall data has an invalid user interface level: {}", ui_text.trim()))?;
    Ok(ActionData {
        base: PathBuf::from(base),
        ui_level,
    })
}

#[cfg(windows)]
fn is_link_or_reparse(meta: &fs::Metadata) -> bool {
    use std::os::windows::fs::MetadataExt;
    const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
    meta.file_type().is_symlink() || (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0
}

#[cfg(not(windows))]
fn is_link_or_reparse(meta: &fs::Metadata) -> bool {
    meta.file_type().is_symlink()
}

fn path_present(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok()
}

fn plain_io_error(error: &io::Error) -> String {
    error.to_string()
}

/// Check that the folder is a Formularly data folder, not a root or shared
/// folder, not a link or junction and not a file. Mirrors the checks of the
/// PowerShell uninstaller.
pub fn validate_base_dir(base: &Path) -> Result<PathBuf, String> {
    let raw = base.to_string_lossy();
    let trimmed = raw.trim_end_matches(['\\', '/']);
    let shown = if trimmed.is_empty() { raw.as_ref() } else { trimmed };
    let name = trimmed.rsplit(['\\', '/']).next().unwrap_or("");
    if name.is_empty() || !name.eq_ignore_ascii_case("Formularly") {
        return Err(format!(
            "Refusing to remove \"{}\": the folder is not Formularly's own data folder.",
            shown
        ));
    }
    if trimmed == "/" || (trimmed.len() == 2 && trimmed.ends_with(':')) {
        return Err(format!(
            "Refusing to remove \"{}\": the filesystem root is not a Formularly data folder.",
            shown
        ));
    }
    let path = PathBuf::from(trimmed);
    match fs::symlink_metadata(&path) {
        Ok(meta) => {
            if is_link_or_reparse(&meta) {
                return Err(format!(
                    "Refusing to remove \"{}\": the folder is a link or junction.",
                    path.display()
                ));
            }
            if meta.file_type().is_file() {
                return Err(format!(
                    "Refusing to remove \"{}\": the path is a file.",
                    path.display()
                ));
            }
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(error) => {
            return Err(format!(
                "Could not read \"{}\": {}",
                path.display(),
                plain_io_error(&error)
            ));
        }
    }
    Ok(path)
}

/// Delete one folder with retries and verify that it is really gone.
///
/// `delete` does the deletion, `wait` receives the retry delay in milliseconds
/// and `log` receives each attempt line. Returns the last plain reason when
/// the folder is still present after every attempt.
pub fn remove_folder_with_retries<D, W, L>(
    folder: &Path,
    attempts: u32,
    retry_delay_millis: u64,
    mut delete: D,
    mut wait: W,
    mut log: L,
) -> Option<String>
where
    D: FnMut(&Path) -> io::Result<()>,
    W: FnMut(u64),
    L: FnMut(&str),
{
    let max_attempts = attempts.max(1);
    let mut last_reason = String::new();
    for attempt in 1..=max_attempts {
        let mut reason = String::new();
        if let Err(error) = delete(folder) {
            reason = plain_io_error(&error);
        }
        if !path_present(folder) {
            log(&format!(
                "{}{}{})",
                folder.display(),
                REMOVED_SUFFIX,
                attempt
            ));
            return None;
        }
        if reason.is_empty() {
            reason = "the folder is still there after deletion".to_string();
        }
        last_reason = reason;
        if attempt < max_attempts {
            log(&format!(
                "{}: still present after attempt {}: {}; retrying",
                folder.display(),
                attempt,
                last_reason
            ));
            wait(retry_delay_millis);
        }
    }
    log(&format!(
        "{}{}{}",
        folder.display(),
        NOT_REMOVED_SUFFIX,
        last_reason
    ));
    Some(last_reason)
}

fn failure_label(failure: &Failure) -> String {
    if DATA_FOLDERS.contains(&failure.folder.as_str()) {
        format!("{} folder", failure.folder)
    } else {
        format!("{} ({})", PARENT_LABEL, failure.path)
    }
}

/// The plain message shown when the action cannot start because its setup data
/// is invalid or a folder is refused.
pub fn format_action_error(error: &str) -> String {
    format!("Formularly could not remove its local data:\n\n{}\n\n{}", error, FAILURE_OUTRO)
}

/// The one-line form written to the installer log.
pub fn explain_failures(failures: &[Failure]) -> String {
    failures
        .iter()
        .map(|failure| format!("{}: {}", failure_label(failure), failure.reason))
        .collect::<Vec<_>>()
        .join("; ")
}

/// The plain message shown to the user.
pub fn format_failure_summary(failures: &[Failure]) -> String {
    let mut text = String::from(FAILURE_INTRO);
    text.push_str("\n\n");
    for (index, failure) in failures.iter().enumerate() {
        if index > 0 {
            text.push_str("\n\n");
        }
        text.push_str(&format!("{}:\n    {}", failure_label(failure), failure.reason));
    }
    text.push_str("\n\n");
    text.push_str(FAILURE_OUTRO);
    text
}

/// Remove Formularly's local data folders from a parsed CustomActionData
/// value. An error means nothing was deleted because the data was invalid or
/// a folder was refused before any deletion started.
pub fn execute_with_options(
    data: &str,
    options: &Options,
    host: &mut dyn Host,
) -> Result<Outcome, String> {
    let action = parse_action_data(data)?;
    let base = validate_base_dir(&action.base)?;
    host.log(&format!("folder {}", base.display()));
    if !path_present(&base) {
        host.log("no data folder; nothing to remove");
        return Ok(Outcome::default());
    }
    let remove = if action.ui_level == SILENT_UI_LEVEL {
        host.log(SILENT_MESSAGE);
        true
    } else {
        let answer = host.ask_keep_data(QUESTION);
        host.log(&format!("UI level {}, answer {}", action.ui_level, answer));
        if Answer::from_dialog_code(answer).removes_data() {
            true
        } else {
            host.log(KEPT_MESSAGE);
            false
        }
    };
    if !remove {
        return Ok(Outcome {
            remove_requested: false,
            kept: true,
            ..Outcome::default()
        });
    }

    // Validate all three folders before deleting any of them.
    let mut targets: Vec<(&str, PathBuf, bool)> = Vec::new();
    for name in DATA_FOLDERS {
        let target = base.join(name);
        match fs::symlink_metadata(&target) {
            Ok(meta) => {
                if is_link_or_reparse(&meta) {
                    return Err(format!(
                        "Refusing to remove \"{}\": the folder is a link or junction.",
                        target.display()
                    ));
                }
                let is_folder = meta.file_type().is_dir();
                targets.push((name, target, is_folder));
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                targets.push((name, target, false));
            }
            Err(error) => {
                return Err(format!(
                    "Could not read \"{}\": {}",
                    target.display(),
                    plain_io_error(&error)
                ));
            }
        }
    }

    let mut outcome = Outcome {
        remove_requested: true,
        kept: false,
        ..Outcome::default()
    };
    for (name, target, is_folder) in &targets {
        if !*is_folder {
            host.log(&format!("{}{}", target.display(), NOT_PRESENT_SUFFIX));
            continue;
        }
        let reason = remove_folder_with_retries(
            target,
            options.attempts,
            options.retry_delay_millis,
            |folder| fs::remove_dir_all(folder),
            |milliseconds| {
                if milliseconds > 0 {
                    std::thread::sleep(std::time::Duration::from_millis(milliseconds));
                }
            },
            |line| host.log(line),
        );
        match reason {
            Some(reason) => outcome.failures.push(Failure {
                folder: (*name).to_string(),
                path: target.display().to_string(),
                reason,
            }),
            None => outcome.removed_folders.push((*name).to_string()),
        }
    }

    // Remove the parent folder only when nothing else is inside it.
    if path_present(&base) {
        match fs::read_dir(&base) {
            Ok(mut entries) => {
                if entries.next().is_some() {
                    host.log(&format!("{}: kept (other files remain)", base.display()));
                    outcome.base_kept_with_entries = true;
                } else {
                    match fs::remove_dir(&base) {
                        Ok(()) => {
                            if path_present(&base) {
                                let reason =
                                    "the folder is still present after removing the empty folder"
                                        .to_string();
                                host.log(&format!(
                                    "{}: still present after removing the empty folder",
                                    base.display()
                                ));
                                outcome.failures.push(Failure {
                                    folder: PARENT_LABEL.to_string(),
                                    path: base.display().to_string(),
                                    reason,
                                });
                            } else {
                                host.log(&format!("{}: removed (empty)", base.display()));
                                outcome.base_removed = true;
                            }
                        }
                        Err(error) => {
                            let reason = plain_io_error(&error);
                            host.log(&format!(
                                "{}{}{}",
                                base.display(),
                                NOT_REMOVED_SUFFIX,
                                reason
                            ));
                            outcome.failures.push(Failure {
                                folder: PARENT_LABEL.to_string(),
                                path: base.display().to_string(),
                                reason,
                            });
                        }
                    }
                }
            }
            Err(error) => {
                let reason = plain_io_error(&error);
                host.log(&format!(
                    "{}{}{}",
                    base.display(),
                    NOT_REMOVED_SUFFIX,
                    reason
                ));
                outcome.failures.push(Failure {
                    folder: PARENT_LABEL.to_string(),
                    path: base.display().to_string(),
                    reason,
                });
            }
        }
    }

    // Verify the whole result rather than trusting each deletion call. A plain
    // file with a data folder's name is not a data folder and is left alone.
    for name in DATA_FOLDERS {
        let target = base.join(name);
        let still_a_folder = match fs::symlink_metadata(&target) {
            Ok(meta) => meta.file_type().is_dir() || is_link_or_reparse(&meta),
            Err(_) => false,
        };
        if still_a_folder && !outcome.failures.iter().any(|failure| failure.folder.as_str() == name) {
            let reason = "it is still present after removal".to_string();
            outcome.failures.push(Failure {
                folder: name.to_string(),
                path: target.display().to_string(),
                reason,
            });
        }
    }

    if outcome.failures.is_empty() {
        host.log(SUCCESS_MESSAGE);
    } else {
        host.log(&format!(
            "some local data could not be removed: {}",
            explain_failures(&outcome.failures)
        ));
        host.show_failure(
            &format_failure_summary(&outcome.failures),
            action.ui_level != SILENT_UI_LEVEL,
        );
    }
    Ok(outcome)
}

/// Remove Formularly's local data folders with the default retry settings.
pub fn execute(data: &str, host: &mut dyn Host) -> Result<Outcome, String> {
    execute_with_options(data, &Options::default(), host)
}

/// The Windows Installer DLL entry point.
///
/// `hInstall` is the installer session handle. Windows Installer calls a DLL
/// custom action with the `__stdcall` calling convention (`extern "system"`
/// in Rust). The function returns `ERROR_SUCCESS` (0) after reporting any
/// cleanup failure in the log and, when a user interface is present, to the
/// user; the uninstall itself still completes so the installed files and
/// registration are removed and the user can delete any locked folder.
#[no_mangle]
pub extern "system" fn FormularlyRemoveData(h_install: u32) -> u32 {
    #[cfg(windows)]
    {
        windows_host::entry(h_install)
    }
    #[cfg(not(windows))]
    {
        let _ = h_install;
        0
    }
}

/// The property Windows Installer fills with the product codes of the older
/// Formularly versions an upgrade removes.
pub const OLDER_PRODUCTS_PROPERTY: &str = "FORMULARLY_OLDER_PRODUCTS";

/// The Windows Installer DLL entry point that closes a running Formularly.
///
/// Runs as an immediate custom action before `InstallValidate`, so the
/// programs are closed before Windows Installer checks for files in use and
/// before an older version is removed. It always returns `ERROR_SUCCESS` (0):
/// a program it cannot close is written to the log and left to Windows
/// Installer's own files-in-use handling.
#[no_mangle]
pub extern "system" fn FormularlyCloseRunning(h_install: u32) -> u32 {
    #[cfg(windows)]
    {
        windows_host::close_entry(h_install)
    }
    #[cfg(not(windows))]
    {
        let _ = h_install;
        0
    }
}

#[cfg(windows)]
mod windows_host {
    use super::{execute_with_options, Host, Options};

    type MsiHandle = u32;

    const ERROR_SUCCESS: u32 = 0;
    const ERROR_MORE_DATA: u32 = 234;

    const INSTALLMESSAGE_WARNING: u32 = 0x0200_0000;
    const INSTALLMESSAGE_USER: u32 = 0x0300_0000;
    const INSTALLMESSAGE_INFO: u32 = 0x0400_0000;
    const MB_OK: u32 = 0x0000_0000;
    const MB_YESNOCANCEL: u32 = 0x0000_0003;
    const MB_ICONWARNING: u32 = 0x0000_0030;
    const MB_ICONQUESTION: u32 = 0x0000_0020;

    #[link(name = "msi")]
    extern "system" {
        fn MsiGetPropertyW(
            h_install: MsiHandle,
            name: *const u16,
            value_buffer: *mut u16,
            value_size: *mut u32,
        ) -> u32;
        fn MsiCreateRecord(parameters: u32) -> MsiHandle;
        fn MsiRecordSetStringW(record: MsiHandle, field: u32, value: *const u16) -> u32;
        fn MsiProcessMessage(
            h_install: MsiHandle,
            message_type: u32,
            record: MsiHandle,
        ) -> i32;
        fn MsiCloseHandle(handle: MsiHandle) -> u32;
        fn MsiGetProductInfoW(
            product: *const u16,
            property: *const u16,
            value_buffer: *mut u16,
            value_size: *mut u32,
        ) -> u32;
    }

    /// The folder an installed product was put in, or an empty string.
    fn product_location(product_code: &str) -> String {
        let code = wide(product_code);
        let property = wide("InstallLocation");
        let mut buffer = vec![0u16; 1024];
        let mut size = buffer.len() as u32;
        let status = unsafe { MsiGetProductInfoW(code.as_ptr(), property.as_ptr(), buffer.as_mut_ptr(), &mut size) };
        if status == ERROR_MORE_DATA {
            buffer = vec![0u16; size as usize + 1];
            size = buffer.len() as u32;
            let status =
                unsafe { MsiGetProductInfoW(code.as_ptr(), property.as_ptr(), buffer.as_mut_ptr(), &mut size) };
            if status != ERROR_SUCCESS {
                return String::new();
            }
        } else if status != ERROR_SUCCESS {
            return String::new();
        }
        let length = (size as usize).min(buffer.len());
        String::from_utf16_lossy(&buffer[..length])
    }

    pub fn close_entry(h_install: MsiHandle) -> u32 {
        use super::close::{close_folders, product_codes, summary, windows::close_running, CloseOptions, MARKER_PROGRAM};
        let host = WindowsHost { h_install };
        let log = |line: &str| {
            host.process(INSTALLMESSAGE_INFO, "Formularly close: [1]", line);
        };
        let mut candidates = Vec::new();
        match host.get_property("INSTALLDIR") {
            Ok(folder) => candidates.push(folder),
            Err(error) => log(&error),
        }
        let older = host.get_property(super::OLDER_PRODUCTS_PROPERTY).unwrap_or_default();
        for code in product_codes(&older) {
            let location = product_location(&code);
            log(&format!("older version {code} folder: {}", if location.is_empty() { "unknown" } else { &location }));
            candidates.push(location);
        }
        let (folders, notes) = close_folders(&candidates, |folder| folder.join(MARKER_PROGRAM).is_file());
        for note in &notes {
            log(note);
        }
        if folders.is_empty() {
            log("no Formularly folder to check");
            return ERROR_SUCCESS;
        }
        for folder in &folders {
            log(&format!("checking {}", folder.display()));
        }
        let outcome = close_running(&folders, &CloseOptions::default());
        for line in summary(&outcome) {
            log(&line);
        }
        ERROR_SUCCESS
    }

    fn wide(text: &str) -> Vec<u16> {
        text.encode_utf16().chain(std::iter::once(0)).collect()
    }

    struct WindowsHost {
        h_install: MsiHandle,
    }

    impl WindowsHost {
        fn get_property(&self, name: &str) -> Result<String, String> {
            let wide_name = wide(name);
            let mut empty = [0u16; 1];
            let mut size: u32 = 0;
            let status = unsafe {
                MsiGetPropertyW(
                    self.h_install,
                    wide_name.as_ptr(),
                    empty.as_mut_ptr(),
                    &mut size,
                )
            };
            if status == ERROR_SUCCESS && size == 0 {
                return Ok(String::new());
            }
            if status != ERROR_MORE_DATA && status != ERROR_SUCCESS {
                return Err(format!(
                    "Windows Installer could not read the setup data for Formularly (error {}).",
                    status
                ));
            }
            let mut buffer = vec![0u16; size as usize + 1];
            let mut capacity = buffer.len() as u32;
            let status = unsafe {
                MsiGetPropertyW(
                    self.h_install,
                    wide_name.as_ptr(),
                    buffer.as_mut_ptr(),
                    &mut capacity,
                )
            };
            if status != ERROR_SUCCESS {
                return Err(format!(
                    "Windows Installer could not read the setup data for Formularly (error {}).",
                    status
                ));
            }
            let length = (capacity as usize).min(buffer.len());
            Ok(String::from_utf16_lossy(&buffer[..length]))
        }

        fn process(&self, message_type: u32, template: &str, text: &str) -> i32 {
            let record = unsafe { MsiCreateRecord(1) };
            if record == 0 {
                return 0;
            }
            let wide_template = wide(template);
            let wide_text = wide(text);
            unsafe {
                let _ = MsiRecordSetStringW(record, 0, wide_template.as_ptr());
                let _ = MsiRecordSetStringW(record, 1, wide_text.as_ptr());
            }
            let result = unsafe { MsiProcessMessage(self.h_install, message_type, record) };
            unsafe {
                MsiCloseHandle(record);
            }
            result
        }

        fn report_error(&mut self, error: &str, interactive: bool) {
            self.log(error);
            self.show_failure(&super::format_action_error(error), interactive);
        }
    }

    impl Host for WindowsHost {
        fn log(&mut self, line: &str) {
            self.process(INSTALLMESSAGE_INFO, "Formularly data: [1]", line);
        }

        fn ask_keep_data(&mut self, question: &str) -> i32 {
            self.process(
                INSTALLMESSAGE_USER | MB_YESNOCANCEL | MB_ICONQUESTION,
                "[1]",
                question,
            )
        }

        fn show_failure(&mut self, message: &str, interactive: bool) {
            if interactive {
                self.process(INSTALLMESSAGE_WARNING | MB_OK | MB_ICONWARNING, "[1]", message);
            }
        }
    }

    pub fn entry(h_install: MsiHandle) -> u32 {
        let mut host = WindowsHost { h_install };
        let data = match host.get_property("CustomActionData") {
            Ok(value) => value,
            Err(error) => {
                host.report_error(&error, true);
                return ERROR_SUCCESS;
            }
        };
        match execute_with_options(&data, &Options::default(), &mut host) {
            Ok(_) => ERROR_SUCCESS,
            Err(error) => {
                host.report_error(&error, true);
                ERROR_SUCCESS
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static COUNTER: AtomicUsize = AtomicUsize::new(0);

    struct TempTree {
        root: PathBuf,
    }

    impl TempTree {
        fn new(tag: &str) -> Self {
            let root = std::env::temp_dir().join(format!(
                "formularly-uninstall-{}-{}-{}",
                tag,
                std::process::id(),
                COUNTER.fetch_add(1, Ordering::SeqCst)
            ));
            fs::create_dir_all(&root).unwrap();
            Self { root }
        }

        fn base(&self) -> PathBuf {
            self.root.join("Formularly")
        }
    }

    impl Drop for TempTree {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.root);
        }
    }

    fn touch(path: &Path, text: &str) {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).unwrap();
        }
        fs::write(path, text).unwrap();
    }

    #[derive(Default)]
    struct RecordingHost {
        logs: Vec<String>,
        questions: Vec<String>,
        failures: Vec<(String, bool)>,
        answer: i32,
    }

    impl Host for RecordingHost {
        fn log(&mut self, line: &str) {
            self.logs.push(line.to_string());
        }

        fn ask_keep_data(&mut self, question: &str) -> i32 {
            self.questions.push(question.to_string());
            self.answer
        }

        fn show_failure(&mut self, message: &str, interactive: bool) {
            self.failures.push((message.to_string(), interactive));
        }
    }

    fn data_for(base: &Path, ui_level: u32) -> String {
        format!("base={};ui={}", base.display(), ui_level)
    }

    #[test]
    fn folder_list_and_retry_defaults_are_fixed() {
        assert_eq!(DATA_FOLDERS, ["ole", "runtime", "certificates"]);
        assert_eq!(DEFAULT_ATTEMPTS, 6);
        assert_eq!(DEFAULT_RETRY_DELAY_MILLIS, 250);
    }

    #[test]
    fn parse_action_data_accepts_base_and_ui_level() {
        let parsed = parse_action_data("base=/home/user/AppData/Local/Formularly/;ui=5").unwrap();
        assert_eq!(parsed.base, PathBuf::from("/home/user/AppData/Local/Formularly/"));
        assert_eq!(parsed.ui_level, 5);
        let parsed = parse_action_data("base=/data/Formularly;ui=2").unwrap();
        assert_eq!(parsed.base, PathBuf::from("/data/Formularly"));
        assert_eq!(parsed.ui_level, 2);
    }

    #[test]
    fn parse_action_data_reports_plain_errors() {
        for (value, needle) in [
            ("", "uninstall did not provide"),
            ("ui=3", "missing the data folder"),
            ("base=/data/Formularly", "missing the user interface level"),
            ("base=;ui=3", "does not name the data folder"),
            ("base=/data/Formularly;ui=many", "invalid user interface level"),
        ] {
            let error = parse_action_data(value).unwrap_err();
            assert!(error.contains(needle), "{value:?} -> {error}");
        }
    }

    #[test]
    fn resolved_local_app_data_folder_path_is_accepted_and_its_parent_is_refused() {
        let action = parse_action_data(r"base=C:\Users\Example\AppData\Local\Formularly;ui=5").unwrap();
        assert_eq!(action.ui_level, 5);
        let validated = validate_base_dir(&action.base).unwrap();
        assert_eq!(validated, PathBuf::from(r"C:\Users\Example\AppData\Local\Formularly"));
        let parent = parse_action_data(r"base=C:\Users\Example\AppData\Local\;ui=5").unwrap();
        let error = validate_base_dir(&parent.base).unwrap_err();
        assert!(error.contains("not Formularly's own data folder"), "{error}");
    }

    #[test]
    fn validate_base_dir_refuses_foreign_and_root_folders() {
        let tree = TempTree::new("validate");
        let base = tree.base();
        fs::create_dir_all(&base).unwrap();
        assert_eq!(validate_base_dir(&base).unwrap(), base);
        let foreign = tree.root.join("Other");
        fs::create_dir_all(&foreign).unwrap();
        let error = validate_base_dir(&foreign).unwrap_err();
        assert!(error.contains("not Formularly's own data folder"), "{error}");
        assert!(validate_base_dir(Path::new("/")).is_err());
        assert!(validate_base_dir(Path::new(r"C:\Users\user\AppData\Local\Other"))
            .unwrap_err()
            .contains("not Formularly's own data folder"));
        assert!(validate_base_dir(Path::new(r"C:\Users\user\AppData\Local\Formularly")).is_ok());
        let file = tree.root.join("Formularly");
        fs::remove_dir(&file).unwrap();
        fs::write(&file, "not a folder").unwrap();
        let error = validate_base_dir(&file).unwrap_err();
        assert!(error.contains("the path is a file"), "{error}");
    }

    #[cfg(unix)]
    #[test]
    fn validate_base_dir_refuses_a_linked_folder() {
        use std::os::unix::fs::symlink;
        let tree = TempTree::new("link");
        let real = tree.root.join("real");
        fs::create_dir_all(&real).unwrap();
        let link = tree.root.join("Formularly");
        symlink(&real, &link).unwrap();
        let error = validate_base_dir(&link).unwrap_err();
        assert!(error.contains("link or junction"), "{error}");
    }

    #[test]
    fn silent_uninstall_removes_all_three_folders_and_the_empty_parent() {
        let tree = TempTree::new("silent");
        let base = tree.base();
        for name in DATA_FOLDERS {
            touch(&base.join(name).join("item.txt"), name);
        }
        let mut host = RecordingHost::default();
        let options = Options {
            attempts: 1,
            retry_delay_millis: 0,
        };
        let outcome = execute_with_options(&data_for(&base, 2), &options, &mut host).unwrap();
        assert!(outcome.remove_requested);
        assert!(!outcome.kept);
        assert_eq!(outcome.removed_folders, vec!["ole", "runtime", "certificates"]);
        assert!(outcome.failures.is_empty());
        assert!(outcome.base_removed);
        assert!(!base.exists());
        assert!(host.questions.is_empty());
        assert!(host.failures.is_empty());
        let logs = host.logs.join("\n");
        assert!(logs.contains(SILENT_MESSAGE), "{logs}");
        assert!(logs.contains("removed (attempt 1)"), "{logs}");
        assert!(logs.contains("removed (empty)"), "{logs}");
        assert!(logs.contains(SUCCESS_MESSAGE), "{logs}");
    }

    #[test]
    fn interactive_only_explicit_no_removes_data() {
        for (answer, removes) in [(7, true), (6, false), (2, false), (0, false)] {
            let tree = TempTree::new("answer");
            let base = tree.base();
            for name in DATA_FOLDERS {
                touch(&base.join(name).join("item.txt"), name);
            }
            let mut host = RecordingHost {
                answer,
                ..RecordingHost::default()
            };
            let options = Options {
                attempts: 1,
                retry_delay_millis: 0,
            };
            let outcome = execute_with_options(&data_for(&base, 3), &options, &mut host).unwrap();
            assert_eq!(host.questions.len(), 1);
            assert!(host.questions[0].contains("Keep this data?"));
            assert!(host.questions[0].contains("Yes = keep data"));
            assert!(host.questions[0].contains("No = remove data"));
            assert!(host.questions[0].contains("Cancel = keep data"));
            let logs = host.logs.join("\n");
            assert!(logs.contains("UI level 3, answer"), "{logs}");
            if removes {
                assert!(outcome.remove_requested, "answer {answer}");
                assert!(!outcome.kept, "answer {answer}");
                assert!(!base.exists(), "answer {answer}");
                assert!(logs.contains(SUCCESS_MESSAGE), "{logs}");
            } else {
                assert!(!outcome.remove_requested, "answer {answer}");
                assert!(outcome.kept, "answer {answer}");
                for name in DATA_FOLDERS {
                    assert!(base.join(name).join("item.txt").is_file(), "answer {answer}");
                }
                assert!(logs.contains(KEPT_MESSAGE), "{logs}");
                assert!(!logs.contains(SUCCESS_MESSAGE), "{logs}");
                assert!(host.failures.is_empty());
            }
        }
    }

    #[test]
    fn parent_is_kept_when_other_entries_remain() {
        let tree = TempTree::new("keep-parent");
        let base = tree.base();
        touch(&base.join("ole").join("item.txt"), "ole");
        touch(&base.join("runtime").join("item.txt"), "runtime");
        touch(&base.join("certificates").join("item.txt"), "certificates");
        touch(&base.join("keep.txt"), "keep");
        let mut host = RecordingHost::default();
        let options = Options {
            attempts: 1,
            retry_delay_millis: 0,
        };
        let outcome = execute_with_options(&data_for(&base, 2), &options, &mut host).unwrap();
        assert!(outcome.removed_folders.len() == 3);
        assert!(outcome.base_kept_with_entries);
        assert!(!outcome.base_removed);
        assert!(base.join("keep.txt").is_file());
        for name in DATA_FOLDERS {
            assert!(!base.join(name).exists());
        }
        let logs = host.logs.join("\n");
        assert!(logs.contains("kept (other files remain)"), "{logs}");
        assert!(logs.contains(SUCCESS_MESSAGE), "{logs}");
    }

    #[test]
    fn files_with_folder_names_and_other_entries_are_left_alone() {
        let tree = TempTree::new("foreign-entries");
        let base = tree.base();
        touch(&base.join("ole").join("item.txt"), "ole");
        touch(&base.join("runtime"), "this is a file, not a folder");
        touch(&base.join("other").join("item.txt"), "other");
        let mut host = RecordingHost::default();
        let options = Options {
            attempts: 1,
            retry_delay_millis: 0,
        };
        let outcome = execute_with_options(&data_for(&base, 2), &options, &mut host).unwrap();
        assert_eq!(outcome.removed_folders, vec!["ole"]);
        assert!(base.join("runtime").is_file());
        assert!(base.join("other").join("item.txt").is_file());
        assert!(outcome.base_kept_with_entries);
        let logs = host.logs.join("\n");
        assert!(logs.contains("runtime"), "{logs}");
        assert!(logs.contains(NOT_PRESENT_SUFFIX), "{logs}");
        assert!(logs.contains("kept (other files remain)"), "{logs}");
        assert!(outcome.failures.is_empty());
    }

    #[test]
    fn missing_data_folder_does_nothing_and_does_not_ask() {
        let tree = TempTree::new("missing");
        let base = tree.base();
        let mut host = RecordingHost::default();
        let outcome = execute_with_options(&data_for(&base, 5), &Options::default(), &mut host).unwrap();
        assert!(!outcome.remove_requested);
        assert!(!outcome.kept);
        assert!(host.questions.is_empty());
        assert!(host.failures.is_empty());
        assert!(host.logs.iter().any(|line| line.contains("no data folder; nothing to remove")));
    }

    #[test]
    fn retries_until_deletion_succeeds_and_logs_each_attempt() {
        let tree = TempTree::new("retry-success");
        let folder = tree.base().join("runtime");
        touch(&folder.join("item.txt"), "runtime");
        let mut calls = 0;
        let mut waits = Vec::new();
        let mut logs = Vec::new();
        let reason = remove_folder_with_retries(
            &folder,
            6,
            25,
            |path| {
                calls += 1;
                if calls < 3 {
                    Err(io::Error::new(io::ErrorKind::PermissionDenied, "Access is denied."))
                } else {
                    fs::remove_dir_all(path)
                }
            },
            |milliseconds| waits.push(milliseconds),
            |line| logs.push(line.to_string()),
        );
        assert!(reason.is_none());
        assert_eq!(calls, 3);
        assert_eq!(waits, vec![25, 25]);
        assert!(logs[0].contains("still present after attempt 1: Access is denied.; retrying"), "{:?}", logs);
        assert!(logs[1].contains("still present after attempt 2"), "{:?}", logs);
        assert!(logs[2].contains("removed (attempt 3)"), "{:?}", logs);
        assert!(!folder.exists());
    }

    #[test]
    fn locked_folder_reports_plain_failure_after_all_attempts() {
        let tree = TempTree::new("locked");
        let folder = tree.base().join("runtime");
        touch(&folder.join("item.txt"), "runtime");
        let mut calls = 0;
        let mut waits = 0;
        let mut logs = Vec::new();
        let message = "The process cannot access the file because it is being used by another process. (os error 32)";
        let reason = remove_folder_with_retries(
            &folder,
            3,
            0,
            |_path| {
                calls += 1;
                Err(io::Error::new(io::ErrorKind::PermissionDenied, message))
            },
            |_milliseconds| waits += 1,
            |line| logs.push(line.to_string()),
        );
        assert_eq!(reason.as_deref(), Some(message));
        assert_eq!(calls, 3);
        assert_eq!(waits, 2);
        assert!(folder.exists());
        let joined = logs.join("\n");
        assert!(joined.contains("still present after attempt 1"), "{joined}");
        assert!(joined.contains("still present after attempt 2"), "{joined}");
        assert!(joined.contains("NOT removed"), "{joined}");
        assert!(!joined.contains("still present after attempt 3"), "{joined}");
        let failure = Failure {
            folder: "runtime".to_string(),
            path: folder.display().to_string(),
            reason: message.to_string(),
        };
        let summary = format_failure_summary(&[failure]);
        assert!(summary.contains(FAILURE_INTRO), "{summary}");
        assert!(summary.contains("runtime folder:"), "{summary}");
        assert!(summary.contains("    "), "{summary}");
        assert!(summary.contains(message), "{summary}");
        assert!(summary.ends_with(FAILURE_OUTRO), "{summary}");
    }

    #[test]
    fn failure_summary_is_plain_and_actionable() {
        let failures = vec![
            Failure {
                folder: "runtime".to_string(),
                path: "/data/Formularly/runtime".to_string(),
                reason: "Access is denied. (os error 5)".to_string(),
            },
            Failure {
                folder: "certificates".to_string(),
                path: "/data/Formularly/certificates".to_string(),
                reason: "the folder is still there after deletion".to_string(),
            },
        ];
        let summary = format_failure_summary(&failures);
        assert!(summary.starts_with("Formularly could not remove some of its local data:\n\n"));
        assert!(summary.contains("runtime folder:\n    Access is denied. (os error 5)"));
        assert!(summary.contains("certificates folder:\n    the folder is still there after deletion"));
        assert!(summary.ends_with("Close Formularly and try again, or delete these folders yourself."));
        let explained = explain_failures(&failures);
        assert!(explained.contains("runtime folder: Access is denied. (os error 5)"));
        assert!(explained.contains("; certificates folder: "));
        let refused = format_action_error("Refusing to remove \"/data/Formularly\": the folder is a link or junction.");
        assert!(refused.starts_with("Formularly could not remove its local data:\n\n"));
        assert!(refused.contains("link or junction"));
        assert!(refused.ends_with(FAILURE_OUTRO));
    }

    #[test]
    fn dialog_codes_remove_only_on_explicit_no() {
        assert_eq!(Answer::from_dialog_code(DIALOG_IDNO), Answer::No);
        assert_eq!(Answer::from_dialog_code(6), Answer::Yes);
        assert_eq!(Answer::from_dialog_code(2), Answer::Cancel);
        assert_eq!(Answer::from_dialog_code(0), Answer::Other);
        assert_eq!(Answer::from_dialog_code(-1), Answer::Other);
        assert!(Answer::No.removes_data());
        assert!(!Answer::Yes.removes_data());
        assert!(!Answer::Cancel.removes_data());
        assert!(!Answer::Other.removes_data());
    }

    #[cfg(unix)]
    #[test]
    fn unreadable_folder_failure_is_reported_by_execute() {
        use std::os::unix::fs::PermissionsExt;
        let tree = TempTree::new("permission");
        let base = tree.base();
        for name in DATA_FOLDERS {
            touch(&base.join(name).join("item.txt"), name);
        }
        fs::set_permissions(&base, fs::Permissions::from_mode(0o555)).unwrap();
        let mut host = RecordingHost {
            answer: 7,
            ..RecordingHost::default()
        };
        let options = Options {
            attempts: 2,
            retry_delay_millis: 0,
        };
        let result = execute_with_options(&data_for(&base, 3), &options, &mut host);
        let restore = fs::set_permissions(&base, fs::Permissions::from_mode(0o755));
        assert!(restore.is_ok());
        let outcome = result.unwrap();
        assert_eq!(outcome.failures.len(), 3, "{:?}", outcome);
        assert!(outcome.failures.iter().all(|failure| failure.reason.to_lowercase().contains("permission denied")), "{:?}", outcome.failures);
        assert!(!outcome.base_removed);
        assert!(outcome.base_kept_with_entries);
        assert_eq!(host.failures.len(), 1);
        let (message, interactive) = &host.failures[0];
        assert!(*interactive);
        assert!(message.contains(FAILURE_INTRO), "{message}");
        assert!(message.contains("runtime folder:"), "{message}");
        assert!(message.contains(FAILURE_OUTRO), "{message}");
        let logs = host.logs.join("\n");
        assert!(logs.contains("some local data could not be removed"), "{logs}");
        assert!(logs.contains("retrying"), "{logs}");
        assert!(logs.contains("NOT removed"), "{logs}");
        assert!(!logs.contains(SUCCESS_MESSAGE), "{logs}");
    }

    #[test]
    fn a_delete_call_that_leaves_the_folder_is_reported_as_a_failure() {
        let tree = TempTree::new("still-there");
        let folder = tree.base().join("runtime");
        touch(&folder.join("item.txt"), "runtime");
        let mut calls = 0;
        let mut waits = 0;
        let mut logs = Vec::new();
        let reason = remove_folder_with_retries(
            &folder,
            2,
            0,
            |_path| {
                calls += 1;
                Ok(())
            },
            |_milliseconds| waits += 1,
            |line| logs.push(line.to_string()),
        );
        assert_eq!(reason.as_deref(), Some("the folder is still there after deletion"));
        assert_eq!(calls, 2);
        assert_eq!(waits, 1);
        assert!(folder.exists());
        let joined = logs.join("\n");
        assert!(joined.contains("still present after attempt 1: the folder is still there after deletion; retrying"), "{joined}");
        assert!(joined.contains("NOT removed: the folder is still there after deletion"), "{joined}");
    }

    #[cfg(unix)]
    #[test]
    fn parent_folder_failure_is_reported_when_an_empty_parent_cannot_be_removed() {
        use std::os::unix::fs::PermissionsExt;
        let tree = TempTree::new("parent-failure");
        let base = tree.base();
        for name in DATA_FOLDERS {
            touch(&base.join(name).join("item.txt"), name);
        }
        fs::set_permissions(&tree.root, fs::Permissions::from_mode(0o555)).unwrap();
        let mut host = RecordingHost::default();
        let options = Options {
            attempts: 1,
            retry_delay_millis: 0,
        };
        let result = execute_with_options(&data_for(&base, 2), &options, &mut host);
        let restore = fs::set_permissions(&tree.root, fs::Permissions::from_mode(0o755));
        assert!(restore.is_ok());
        let outcome = result.unwrap();
        assert_eq!(outcome.removed_folders.len(), 3);
        assert!(!outcome.base_removed);
        assert!(!outcome.base_kept_with_entries);
        assert_eq!(outcome.failures.len(), 1, "{:?}", outcome.failures);
        let failure = &outcome.failures[0];
        assert_eq!(failure.folder, PARENT_LABEL);
        assert!(failure.reason.to_lowercase().contains("permission denied"), "{}", failure.reason);
        assert!(base.exists());
        let (message, interactive) = &host.failures[0];
        assert!(!*interactive, "silent mode only logs the failure");
        assert!(message.contains("Formularly folder ("), "{message}");
        assert!(message.contains(FAILURE_OUTRO), "{message}");
    }

    #[cfg(unix)]
    #[test]
    fn linked_data_folder_is_refused_before_anything_is_deleted() {
        use std::os::unix::fs::symlink;
        let tree = TempTree::new("linked-target");
        let base = tree.base();
        touch(&base.join("ole").join("item.txt"), "ole");
        let outside = tree.root.join("outside");
        touch(&outside.join("keep.txt"), "keep");
        symlink(&outside, base.join("runtime")).unwrap();
        let mut host = RecordingHost {
            answer: 7,
            ..RecordingHost::default()
        };
        let error = execute_with_options(&data_for(&base, 3), &Options::default(), &mut host).unwrap_err();
        assert!(error.contains("link or junction"), "{error}");
        assert!(base.join("ole").join("item.txt").is_file(), "nothing may be deleted before a refusal");
        assert!(outside.join("keep.txt").is_file());
        assert!(host.failures.is_empty(), "refusals are returned to the caller");
    }
}
