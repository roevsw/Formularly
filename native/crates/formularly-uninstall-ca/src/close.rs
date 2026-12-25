//! Closing a running Formularly before Windows Installer replaces or removes
//! its files.
//!
//! A program that is still running keeps its old files open. Windows
//! Installer then renames the open files, installs the new ones beside them
//! and leaves the old program running until the next restart, so the user
//! keeps working with the old version. Formularly's programs have no window
//! that answers the Restart Manager, so the installer cannot close them by
//! itself.
//!
//! [`crate::FormularlyCloseRunning`] runs as an immediate custom action before
//! `InstallValidate`, for an install, an upgrade and an uninstall alike. It
//! finds every program started from the Formularly folder (and from the folder
//! of an older Formularly that the upgrade removes), asks each visible window
//! to close, waits, and then ends whatever is still running. The editor keeps
//! its draft as the user types, so ending it does not lose the equation.
//!
//! The folder logic does not depend on Windows and is unit-tested everywhere.

use std::path::{Path, PathBuf};

/// The program every Formularly folder holds; a folder without it is not
/// closed, whatever the installer properties say.
pub const MARKER_PROGRAM: &str = "formularly.exe";

pub const DEFAULT_GRACE_MILLIS: u64 = 5_000;
pub const DEFAULT_END_WAIT_MILLIS: u64 = 5_000;
pub const POLL_MILLIS: u64 = 100;

pub const NOTHING_RUNNING: &str = "no Formularly program is running";
pub const ALL_CLOSED: &str = "every Formularly program is closed";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CloseOptions {
    /// How long the windows get to close after they are asked.
    pub grace_millis: u64,
    /// How long to wait for a program after it is ended.
    pub end_wait_millis: u64,
}

impl Default for CloseOptions {
    fn default() -> Self {
        Self {
            grace_millis: DEFAULT_GRACE_MILLIS,
            end_wait_millis: DEFAULT_END_WAIT_MILLIS,
        }
    }
}

/// What happened to the programs that were found.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct CloseOutcome {
    /// Programs found in the folders, as "name (process id)".
    pub found: Vec<String>,
    /// Windows that were asked to close.
    pub windows_asked: usize,
    /// Programs that closed after their window was asked.
    pub closed: Vec<String>,
    /// Programs that were ended.
    pub ended: Vec<String>,
    /// Programs still running at the end, with the reason.
    pub remaining: Vec<String>,
}

/// Turn a path into the form used for comparison: backslashes, no `\\?\`
/// prefix, no trailing separator, lower case.
pub fn comparable(path: &str) -> String {
    let mut text = path.trim().replace('/', "\\");
    if let Some(rest) = text.strip_prefix(r"\\?\UNC\") {
        text = format!(r"\\{rest}");
    } else if let Some(rest) = text.strip_prefix(r"\\?\") {
        text = rest.to_string();
    }
    while text.ends_with('\\') && text.len() > 1 {
        text.pop();
    }
    text.to_lowercase()
}

/// True when `program` lies inside `folder` (at any depth).
pub fn is_inside(folder: &str, program: &str) -> bool {
    let folder = comparable(folder);
    let program = comparable(program);
    if folder.is_empty() || program.len() <= folder.len() {
        return false;
    }
    program.starts_with(&folder) && program.as_bytes()[folder.len()] == b'\\'
}

/// A drive root, a share root or an empty value is never a Formularly folder.
pub fn is_root(folder: &str) -> bool {
    let text = comparable(folder);
    if text.is_empty() || text == "\\" {
        return true;
    }
    if text.len() == 2 && text.ends_with(':') {
        return true;
    }
    if let Some(rest) = text.strip_prefix("\\\\") {
        // \\server or \\server\share
        return rest.split('\\').filter(|part| !part.is_empty()).count() <= 2;
    }
    false
}

/// The folders whose programs are closed: the folder being installed or
/// removed and the folders of older versions the upgrade removes. Empty
/// values, roots, repeats and folders without [`MARKER_PROGRAM`] are left out;
/// `has_marker` checks the folder on disk.
pub fn close_folders<F>(candidates: &[String], mut has_marker: F) -> (Vec<PathBuf>, Vec<String>)
where
    F: FnMut(&Path) -> bool,
{
    let mut folders: Vec<PathBuf> = Vec::new();
    let mut seen: Vec<String> = Vec::new();
    let mut notes: Vec<String> = Vec::new();
    for candidate in candidates {
        let trimmed = candidate.trim().trim_matches('\0');
        if trimmed.is_empty() {
            continue;
        }
        let key = comparable(trimmed);
        if seen.contains(&key) {
            continue;
        }
        seen.push(key);
        if is_root(trimmed) {
            notes.push(format!("{trimmed}: skipped (not a program folder)"));
            continue;
        }
        let folder = PathBuf::from(trimmed.trim_end_matches(['\\', '/']));
        if !has_marker(&folder) {
            notes.push(format!("{}: skipped (no {MARKER_PROGRAM})", folder.display()));
            continue;
        }
        folders.push(folder);
    }
    (folders, notes)
}

/// Split the product codes Windows Installer stores in the upgrade property.
pub fn product_codes(value: &str) -> Vec<String> {
    value
        .split(';')
        .map(|code| code.trim().trim_matches('\0'))
        .filter(|code| code.starts_with('{') && code.ends_with('}') && code.len() == 38)
        .map(str::to_string)
        .collect()
}

/// The program name and process id as shown in the log.
pub fn label(path: &str, pid: u32) -> String {
    let name = path.rsplit(['\\', '/']).next().unwrap_or(path);
    format!("{name} ({pid})")
}

/// The log lines for an outcome.
pub fn summary(outcome: &CloseOutcome) -> Vec<String> {
    if outcome.found.is_empty() {
        return vec![NOTHING_RUNNING.to_string()];
    }
    let mut lines = vec![format!("running: {}", outcome.found.join(", "))];
    lines.push(format!("windows asked to close: {}", outcome.windows_asked));
    if !outcome.closed.is_empty() {
        lines.push(format!("closed: {}", outcome.closed.join(", ")));
    }
    if !outcome.ended.is_empty() {
        lines.push(format!("ended: {}", outcome.ended.join(", ")));
    }
    if outcome.remaining.is_empty() {
        lines.push(ALL_CLOSED.to_string());
    } else {
        lines.push(format!(
            "still running: {}; Windows Installer will ask to close it or to restart",
            outcome.remaining.join(", ")
        ));
    }
    lines
}

#[cfg(windows)]
pub mod windows {
    //! Finding, closing and ending the programs.

    use super::{is_inside, label, CloseOptions, CloseOutcome, POLL_MILLIS};
    use std::path::PathBuf;
    use std::time::{Duration, Instant};

    type Handle = isize;
    type Hwnd = isize;

    const TH32CS_SNAPPROCESS: u32 = 0x0000_0002;
    const INVALID_HANDLE_VALUE: Handle = -1;
    const PROCESS_TERMINATE: u32 = 0x0001;
    const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
    const SYNCHRONIZE: u32 = 0x0010_0000;
    const WAIT_OBJECT_0: u32 = 0;
    const WM_CLOSE: u32 = 0x0010;
    const MAX_PATH_CHARS: usize = 32_768;

    #[repr(C)]
    struct ProcessEntry32W {
        dw_size: u32,
        cnt_usage: u32,
        th32_process_id: u32,
        th32_default_heap_id: usize,
        th32_module_id: u32,
        cnt_threads: u32,
        th32_parent_process_id: u32,
        pc_pri_class_base: i32,
        dw_flags: u32,
        sz_exe_file: [u16; 260],
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateToolhelp32Snapshot(flags: u32, process_id: u32) -> Handle;
        fn Process32FirstW(snapshot: Handle, entry: *mut ProcessEntry32W) -> i32;
        fn Process32NextW(snapshot: Handle, entry: *mut ProcessEntry32W) -> i32;
        fn OpenProcess(access: u32, inherit: i32, process_id: u32) -> Handle;
        fn QueryFullProcessImageNameW(process: Handle, flags: u32, name: *mut u16, size: *mut u32) -> i32;
        fn WaitForSingleObject(handle: Handle, millis: u32) -> u32;
        fn TerminateProcess(process: Handle, exit_code: u32) -> i32;
        fn CloseHandle(handle: Handle) -> i32;
        fn GetCurrentProcessId() -> u32;
        fn GetLastError() -> u32;
    }

    #[link(name = "user32")]
    extern "system" {
        fn EnumWindows(callback: extern "system" fn(Hwnd, isize) -> i32, data: isize) -> i32;
        fn GetWindowThreadProcessId(window: Hwnd, process_id: *mut u32) -> u32;
        fn IsWindowVisible(window: Hwnd) -> i32;
        fn GetWindow(window: Hwnd, command: u32) -> Hwnd;
        fn GetWindowTextLengthW(window: Hwnd) -> i32;
        fn PostMessageW(window: Hwnd, message: u32, wparam: usize, lparam: isize) -> i32;
    }

    const GW_OWNER: u32 = 4;

    /// One program found in a Formularly folder, with an open handle.
    pub struct Running {
        pub pid: u32,
        pub path: String,
        handle: Handle,
        can_end: bool,
    }

    impl Running {
        pub fn label(&self) -> String {
            label(&self.path, self.pid)
        }

        fn has_exited(&self) -> bool {
            unsafe { WaitForSingleObject(self.handle, 0) == WAIT_OBJECT_0 }
        }
    }

    impl Drop for Running {
        fn drop(&mut self) {
            unsafe {
                CloseHandle(self.handle);
            }
        }
    }

    fn image_path(handle: Handle) -> Option<String> {
        let mut buffer = vec![0u16; MAX_PATH_CHARS];
        let mut size = buffer.len() as u32;
        let ok = unsafe { QueryFullProcessImageNameW(handle, 0, buffer.as_mut_ptr(), &mut size) };
        if ok == 0 {
            return None;
        }
        Some(String::from_utf16_lossy(&buffer[..size as usize]))
    }

    /// Every program running from one of the folders, except this process.
    pub fn find(folders: &[PathBuf]) -> Vec<Running> {
        let folders: Vec<String> = folders.iter().map(|folder| folder.display().to_string()).collect();
        let own = unsafe { GetCurrentProcessId() };
        let mut found = Vec::new();
        let snapshot = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
        if snapshot == INVALID_HANDLE_VALUE || snapshot == 0 {
            return found;
        }
        let mut entry: ProcessEntry32W = unsafe { std::mem::zeroed() };
        entry.dw_size = std::mem::size_of::<ProcessEntry32W>() as u32;
        let mut more = unsafe { Process32FirstW(snapshot, &mut entry) } != 0;
        while more {
            let pid = entry.th32_process_id;
            if pid != 0 && pid != own {
                let mut can_end = true;
                let mut handle =
                    unsafe { OpenProcess(PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, 0, pid) };
                if handle == 0 {
                    can_end = false;
                    handle = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, 0, pid) };
                }
                if handle != 0 {
                    match image_path(handle) {
                        Some(path) if folders.iter().any(|folder| is_inside(folder, &path)) => {
                            found.push(Running { pid, path, handle, can_end });
                        }
                        _ => unsafe {
                            CloseHandle(handle);
                        },
                    }
                }
            }
            more = unsafe { Process32NextW(snapshot, &mut entry) } != 0;
        }
        unsafe {
            CloseHandle(snapshot);
        }
        found
    }

    struct WindowSearch {
        pids: Vec<u32>,
        windows: Vec<Hwnd>,
    }

    extern "system" fn collect_window(window: Hwnd, data: isize) -> i32 {
        let search = unsafe { &mut *(data as *mut WindowSearch) };
        let mut pid = 0u32;
        unsafe {
            GetWindowThreadProcessId(window, &mut pid);
        }
        if search.pids.contains(&pid) && is_main_window(window) {
            search.windows.push(window);
        }
        1
    }

    /// A window the user sees and closes: visible, not owned by another
    /// window, with a title. The window library also keeps an untitled
    /// helper window that reports itself as visible; a close request to that
    /// one leaves the program running without any window, so it is never
    /// asked.
    fn is_main_window(window: Hwnd) -> bool {
        unsafe {
            IsWindowVisible(window) != 0 && GetWindow(window, GW_OWNER) == 0 && GetWindowTextLengthW(window) > 0
        }
    }

    /// Ask every main window of the programs to close.
    fn ask_windows_to_close(pids: &[u32]) -> usize {
        let mut search = WindowSearch {
            pids: pids.to_vec(),
            windows: Vec::new(),
        };
        unsafe {
            EnumWindows(collect_window, &mut search as *mut WindowSearch as isize);
        }
        let mut asked = 0;
        for window in &search.windows {
            if unsafe { PostMessageW(*window, WM_CLOSE, 0, 0) } != 0 {
                asked += 1;
            }
        }
        asked
    }

    fn wait_for_exit(programs: &[Running], millis: u64) {
        let deadline = Instant::now() + Duration::from_millis(millis);
        while programs.iter().any(|program| !program.has_exited()) && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(POLL_MILLIS));
        }
    }

    /// Close every program running from the folders: ask the windows first,
    /// then end what is still running.
    pub fn close_running(folders: &[PathBuf], options: &CloseOptions) -> CloseOutcome {
        let programs = find(folders);
        let mut outcome = CloseOutcome {
            found: programs.iter().map(Running::label).collect(),
            ..CloseOutcome::default()
        };
        if programs.is_empty() {
            return outcome;
        }
        let pids: Vec<u32> = programs.iter().map(|program| program.pid).collect();
        outcome.windows_asked = ask_windows_to_close(&pids);
        if outcome.windows_asked > 0 {
            wait_for_exit(&programs, options.grace_millis);
        }
        for program in &programs {
            if program.has_exited() {
                outcome.closed.push(program.label());
                continue;
            }
            if !program.can_end {
                outcome.remaining.push(format!("{} (no permission to end it)", program.label()));
                continue;
            }
            if unsafe { TerminateProcess(program.handle, 1) } == 0 {
                let code = unsafe { GetLastError() };
                if !program.has_exited() {
                    outcome.remaining.push(format!("{} (Windows error {code})", program.label()));
                    continue;
                }
            }
            let waited = unsafe { WaitForSingleObject(program.handle, options.end_wait_millis.min(u32::MAX as u64) as u32) };
            if waited == WAIT_OBJECT_0 {
                outcome.ended.push(program.label());
            } else {
                outcome.remaining.push(format!("{} (did not end in time)", program.label()));
            }
        }
        outcome
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paths_compare_without_case_prefix_or_trailing_separator() {
        assert_eq!(comparable(r"C:\Program Files\Formularly\"), r"c:\program files\formularly");
        assert_eq!(comparable(r"\\?\C:\Program Files\Formularly"), r"c:\program files\formularly");
        assert_eq!(comparable("C:/Program Files/Formularly/"), r"c:\program files\formularly");
        assert_eq!(comparable(r"\\?\UNC\server\share\Formularly"), r"\\server\share\formularly");
    }

    #[test]
    fn only_programs_inside_the_folder_match() {
        let folder = r"C:\Program Files\Formularly\";
        assert!(is_inside(folder, r"C:\Program Files\Formularly\formularly.exe"));
        assert!(is_inside(folder, r"\\?\c:\program files\formularly\formularly-window.exe"));
        assert!(is_inside(folder, r"C:\Program Files\Formularly\bin\tool.exe"));
        assert!(!is_inside(folder, r"C:\Program Files\Formularly Tools\formularly.exe"));
        assert!(!is_inside(folder, r"C:\Program Files\Formularly"));
        assert!(!is_inside(folder, r"D:\equation_editor\target\release\formularly.exe"));
        assert!(!is_inside("", r"C:\Program Files\Formularly\formularly.exe"));
    }

    #[test]
    fn roots_are_never_program_folders() {
        for root in ["", "  ", r"C:\", "C:", "c:/", r"\", r"\\server", r"\\server\share\", r"\\?\C:\"] {
            assert!(is_root(root), "{root:?}");
        }
        for folder in [r"C:\Program Files\Formularly", r"D:\Apps\Formularly\", r"\\server\share\Formularly"] {
            assert!(!is_root(folder), "{folder:?}");
        }
    }

    #[test]
    fn close_folders_keep_real_formularly_folders_once() {
        let candidates = vec![
            r"C:\Program Files\Formularly\".to_string(),
            r"c:\program files\formularly".to_string(),
            String::new(),
            r"C:\".to_string(),
            r"D:\Old\Formularly\".to_string(),
            r"D:\Empty\".to_string(),
        ];
        let (folders, notes) = close_folders(&candidates, |folder| !folder.display().to_string().contains("Empty"));
        assert_eq!(
            folders,
            vec![PathBuf::from(r"C:\Program Files\Formularly"), PathBuf::from(r"D:\Old\Formularly")]
        );
        let notes = notes.join("\n");
        assert!(notes.contains(r"C:\: skipped (not a program folder)"), "{notes}");
        assert!(notes.contains(r"D:\Empty: skipped (no formularly.exe)"), "{notes}");
    }

    #[test]
    fn product_codes_are_read_from_the_upgrade_property() {
        let value = "{8FD4E786-A323-5CB0-9E13-4E868F9BEC96};{11111111-2222-3333-4444-555555555555}; ;bad";
        assert_eq!(
            product_codes(value),
            vec![
                "{8FD4E786-A323-5CB0-9E13-4E868F9BEC96}".to_string(),
                "{11111111-2222-3333-4444-555555555555}".to_string(),
            ]
        );
        assert!(product_codes("").is_empty());
    }

    #[test]
    fn summary_says_what_happened() {
        assert_eq!(summary(&CloseOutcome::default()), vec![NOTHING_RUNNING.to_string()]);
        let outcome = CloseOutcome {
            found: vec!["formularly-window.exe (10)".into(), "formularly.exe (11)".into()],
            windows_asked: 1,
            closed: vec!["formularly-window.exe (10)".into()],
            ended: vec!["formularly.exe (11)".into()],
            remaining: vec![],
        };
        let lines = summary(&outcome).join("\n");
        assert!(lines.contains("running: formularly-window.exe (10), formularly.exe (11)"), "{lines}");
        assert!(lines.contains("windows asked to close: 1"), "{lines}");
        assert!(lines.contains("closed: formularly-window.exe (10)"), "{lines}");
        assert!(lines.contains("ended: formularly.exe (11)"), "{lines}");
        assert!(lines.ends_with(ALL_CLOSED), "{lines}");
        let stuck = CloseOutcome {
            found: vec!["formularly.exe (11)".into()],
            remaining: vec!["formularly.exe (11) (no permission to end it)".into()],
            ..CloseOutcome::default()
        };
        let lines = summary(&stuck).join("\n");
        assert!(lines.contains("still running: formularly.exe (11) (no permission to end it)"), "{lines}");
        assert!(!lines.contains(ALL_CLOSED), "{lines}");
    }

    #[test]
    fn labels_name_the_program_and_its_process() {
        assert_eq!(label(r"C:\Program Files\Formularly\formularly.exe", 42), "formularly.exe (42)");
    }

    /// A real program started from a Formularly folder is ended, and one
    /// started elsewhere is left alone.
    #[cfg(windows)]
    #[test]
    fn a_running_program_in_the_folder_is_ended_and_others_are_left_alone() {
        use std::process::{Command, Stdio};
        let root = std::env::temp_dir().join(format!("formularly-close-{}", std::process::id()));
        let inside = root.join("Formularly");
        let outside = root.join("Other");
        std::fs::create_dir_all(&inside).unwrap();
        std::fs::create_dir_all(&outside).unwrap();
        let system = std::env::var_os("SystemRoot").map(PathBuf::from).unwrap().join("System32").join("ping.exe");
        let inside_program = inside.join("formularly-test-wait.exe");
        let outside_program = outside.join("formularly-test-wait.exe");
        std::fs::copy(&system, &inside_program).unwrap();
        std::fs::copy(&system, &outside_program).unwrap();
        std::fs::write(inside.join(MARKER_PROGRAM), b"marker").unwrap();
        let start = |program: &Path| {
            Command::new(program)
                .args(["-n", "60", "127.0.0.1"])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .spawn()
                .unwrap()
        };
        let mut in_child = start(&inside_program);
        let mut out_child = start(&outside_program);
        let candidates = vec![inside.display().to_string()];
        let (folders, _) = close_folders(&candidates, |folder| folder.join(MARKER_PROGRAM).is_file());
        assert_eq!(folders, vec![inside.clone()]);
        let outcome = windows::close_running(
            &folders,
            &CloseOptions {
                grace_millis: 500,
                end_wait_millis: 5_000,
            },
        );
        let in_label = label(&inside_program.display().to_string(), in_child.id());
        let in_status = in_child.try_wait().unwrap();
        let out_status = out_child.try_wait().unwrap();
        let _ = out_child.kill();
        let _ = out_child.wait();
        let _ = in_child.kill();
        let _ = in_child.wait();
        let _ = std::fs::remove_dir_all(&root);
        assert_eq!(outcome.found, vec![in_label.clone()], "{outcome:?}");
        assert_eq!(outcome.ended, vec![in_label], "{outcome:?}");
        assert!(outcome.remaining.is_empty(), "{outcome:?}");
        assert!(in_status.is_some(), "the program in the folder must have ended");
        assert!(out_status.is_none(), "a program outside the folder must keep running");
        let again = windows::find(&folders);
        assert!(again.is_empty());
    }
}
