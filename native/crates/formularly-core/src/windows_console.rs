//! Standard I/O setup for the Windows GUI-subsystem executables.
//!
//! Formularly uses the Windows GUI subsystem so Word, PowerPoint, DCOM and the
//! Start menu never open a console window. A GUI-subsystem process starts with
//! invalid standard handles unless its parent explicitly passed inherited
//! redirected handles (a file or pipe). The rules implemented here are:
//!
//! * Never replace a valid inherited standard handle: shell redirection such
//!   as `formularly --version > out.txt` and a process helper reading pipes
//!   rely on those handles.
//! * If any standard handle is missing, attach to the parent console. When
//!   that succeeds, open `CONIN$` for a missing stdin and `CONOUT$` for
//!   missing stdout/stderr and install them with `SetStdHandle`. Opening
//!   `CONOUT$`/`CONIN$` is required: `AttachConsole` alone does not make the
//!   GUI process's standard handles point at the console.
//! * If attaching fails (started by Explorer, Word, DCOM or another process
//!   without a console), keep valid inherited handles and fill only the
//!   missing handles with `NUL` so stray diagnostic writes cannot fail or
//!   create a console window.
//!
//! PowerShell and `cmd` decide whether to wait based on the PE subsystem:
//! `cmd /c` and batch files wait for a GUI-subsystem program, while PowerShell
//! launches one asynchronously and does not read its redirected pipes. The
//! console-subsystem `formularly.com` companion runs `formularly.exe` with
//! inherited handles and waits, which gives PowerShell the same synchronous
//! behaviour as a console program without changing the GUI subsystem of
//! `formularly.exe`.

/// Index of the standard handles in [`StdIoPlan::targets`].
pub const STDIN_INDEX: usize = 0;
pub const STDOUT_INDEX: usize = 1;
pub const STDERR_INDEX: usize = 2;

/// What to do with one standard handle.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StdHandleTarget {
    /// Keep the handle inherited from the parent (file, pipe or console).
    Preserve,
    /// Open `CONIN$` (stdin) or `CONOUT$` (stdout/stderr) and set it.
    Console,
    /// Open the null device and set it, because no console is available.
    Null,
}

/// Decide whether attaching to the parent console can help.
pub fn should_attach_console(valid: [bool; 3]) -> bool {
    valid.iter().any(|value| !*value)
}

/// Decide what to do with each standard handle.
///
/// `valid[i]` is true when the process already has a usable inherited handle
/// for that stream (file, pipe or existing console). `attached` says whether
/// `AttachConsole(ATTACH_PARENT_PROCESS)` succeeded.
pub fn plan_std_io(valid: [bool; 3], attached: bool) -> [StdHandleTarget; 3] {
    let mut targets = [StdHandleTarget::Preserve; 3];
    for (index, is_valid) in valid.iter().enumerate() {
        targets[index] = if *is_valid {
            StdHandleTarget::Preserve
        } else if attached {
            StdHandleTarget::Console
        } else {
            StdHandleTarget::Null
        };
    }
    targets
}

#[cfg(windows)]
mod windows {
    use super::{plan_std_io, should_attach_console, StdHandleTarget};

    #[link(name = "kernel32")]
    extern "system" {
        fn AttachConsole(dw_process_id: u32) -> i32;
        fn CreateFileW(
            name: *const u16,
            access: u32,
            share: u32,
            security: *mut core::ffi::c_void,
            creation: u32,
            flags: u32,
            template: isize,
        ) -> isize;
        fn GetStdHandle(std_handle: u32) -> isize;
        fn GetFileType(handle: isize) -> u32;
        fn SetStdHandle(std_handle: u32, handle: isize) -> i32;
    }

    const ATTACH_PARENT_PROCESS: u32 = 0xFFFF_FFFF;
    const STD_INPUT_HANDLE: u32 = 0xFFFF_FFF6; // -10
    const STD_OUTPUT_HANDLE: u32 = 0xFFFF_FFF5; // -11
    const STD_ERROR_HANDLE: u32 = 0xFFFF_FFF4; // -12
    const INVALID_HANDLE_VALUE: isize = -1;
    const GENERIC_READ: u32 = 0x8000_0000;
    const GENERIC_WRITE: u32 = 0x4000_0000;
    const FILE_SHARE_READ_WRITE: u32 = 0x0000_0003;
    const OPEN_EXISTING: u32 = 3;
    const FILE_TYPE_UNKNOWN: u32 = 0;

    fn usable_handle(handle: isize) -> bool {
        if handle == 0 || handle == INVALID_HANDLE_VALUE {
            return false;
        }
        unsafe { GetFileType(handle) != FILE_TYPE_UNKNOWN }
    }

    unsafe fn open_device(name: &str, access: u32) -> isize {
        let wide: Vec<u16> = name.encode_utf16().chain(std::iter::once(0)).collect();
        CreateFileW(
            wide.as_ptr(),
            access,
            FILE_SHARE_READ_WRITE,
            std::ptr::null_mut(),
            OPEN_EXISTING,
            0,
            0,
        )
    }

    unsafe fn install_target(kind: u32, index: usize, target: StdHandleTarget) {
        match target {
            StdHandleTarget::Preserve => {}
            StdHandleTarget::Console => {
                let name = if index == super::STDIN_INDEX { "CONIN$" } else { "CONOUT$" };
                let handle = open_device(name, GENERIC_READ | GENERIC_WRITE);
                if handle != INVALID_HANDLE_VALUE && handle != 0 {
                    let _ = SetStdHandle(kind, handle);
                    return;
                }
                // If the console device cannot be opened, avoid leaving an
                // invalid standard handle behind.
                let null = open_device("NUL", GENERIC_READ | GENERIC_WRITE);
                if null != INVALID_HANDLE_VALUE && null != 0 {
                    let _ = SetStdHandle(kind, null);
                }
            }
            StdHandleTarget::Null => {
                let null = open_device("NUL", GENERIC_READ | GENERIC_WRITE);
                if null != INVALID_HANDLE_VALUE && null != 0 {
                    let _ = SetStdHandle(kind, null);
                }
            }
        }
    }

    /// Set up the standard handles for a GUI-subsystem process.
    pub fn attach_parent_console() {
        let kinds = [STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE];
        unsafe {
            let valid = [
                usable_handle(GetStdHandle(kinds[0])),
                usable_handle(GetStdHandle(kinds[1])),
                usable_handle(GetStdHandle(kinds[2])),
            ];
            let attached = if should_attach_console(valid) {
                AttachConsole(ATTACH_PARENT_PROCESS) != 0
            } else {
                false
            };
            let targets = plan_std_io(valid, attached);
            for (index, target) in targets.iter().enumerate() {
                install_target(kinds[index], index, *target);
            }
        }
    }
}

#[cfg(windows)]
pub use windows::attach_parent_console;

/// On non-Windows systems there is no console attachment to perform.
#[cfg(not(windows))]
pub fn attach_parent_console() {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_inherited_handles_are_preserved_even_with_a_console() {
        let targets = plan_std_io([true, true, true], true);
        assert_eq!(targets, [StdHandleTarget::Preserve; 3]);
        let targets = plan_std_io([true, true, true], false);
        assert_eq!(targets, [StdHandleTarget::Preserve; 3]);
        assert!(!should_attach_console([true, true, true]));
    }

    #[test]
    fn redirected_output_is_not_overwritten_by_console_or_null() {
        // stdout and stderr are redirected files/pipes; stdin is missing.
        let targets = plan_std_io([false, true, true], true);
        assert_eq!(
            targets,
            [
                StdHandleTarget::Console,
                StdHandleTarget::Preserve,
                StdHandleTarget::Preserve
            ]
        );
        let targets = plan_std_io([false, true, true], false);
        assert_eq!(
            targets,
            [
                StdHandleTarget::Null,
                StdHandleTarget::Preserve,
                StdHandleTarget::Preserve
            ]
        );
    }

    #[test]
    fn attached_console_fills_missing_handles_with_console_devices() {
        let targets = plan_std_io([false, false, false], true);
        assert_eq!(
            targets,
            [
                StdHandleTarget::Console,
                StdHandleTarget::Console,
                StdHandleTarget::Console
            ]
        );
        let targets = plan_std_io([true, false, false], true);
        assert_eq!(
            targets,
            [
                StdHandleTarget::Preserve,
                StdHandleTarget::Console,
                StdHandleTarget::Console
            ]
        );
        assert!(should_attach_console([false, false, false]));
    }

    #[test]
    fn no_parent_console_falls_back_to_null_only_for_missing_handles() {
        let targets = plan_std_io([false, false, false], false);
        assert_eq!(
            targets,
            [
                StdHandleTarget::Null,
                StdHandleTarget::Null,
                StdHandleTarget::Null
            ]
        );
        // Redirected stdout remains a valid file/pipe even when no console
        // could be attached (for example a service or GUI host).
        let targets = plan_std_io([false, true, false], false);
        assert_eq!(
            targets,
            [
                StdHandleTarget::Null,
                StdHandleTarget::Preserve,
                StdHandleTarget::Null
            ]
        );
    }
}
