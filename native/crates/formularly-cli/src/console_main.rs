//! Console-subsystem launcher for the windowed `formularly.exe`.
//!
//! `formularly.exe` must use the Windows GUI subsystem so Word, PowerPoint,
//! DCOM and the Start menu never create a console window. PowerShell treats
//! every GUI-subsystem program as asynchronous and does not read its
//! redirected standard-output pipe. This tiny console-subsystem program is
//! installed beside it as `formularly.com` (cmd.exe and PowerShell resolve
//! `.com` before `.exe` when the user types `formularly`). It starts the real
//! executable with inherited standard handles, waits for it and returns its
//! exit code, so output redirection, waiting and `$LASTEXITCODE` work exactly
//! as for a console program.

use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// The real executable next to this launcher.
///
/// The installed launcher is `formularly.com` next to `formularly.exe`; a
/// development build can run `formularly-console.exe` next to `formularly.exe`
/// (or `formularly` on other systems).
pub fn target_executable(current_exe: &Path) -> PathBuf {
    let directory = current_exe.parent().unwrap_or_else(|| Path::new("."));
    if cfg!(windows) {
        directory.join("formularly.exe")
    } else {
        directory.join("formularly")
    }
}

/// Convert a finished process status into the exit code this launcher returns.
pub fn exit_code_for(status: std::process::ExitStatus) -> i32 {
    status.code().unwrap_or(1)
}

fn main() {
    let current = std::env::current_exe().unwrap_or_else(|_| PathBuf::from("formularly.com"));
    let target = target_executable(&current);
    let mut command = Command::new(&target);
    command.args(std::env::args_os().skip(1).map(OsString::from));
    command
        .stdin(Stdio::inherit())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit());
    let code = match command.status() {
        Ok(status) => exit_code_for(status),
        Err(error) => {
            eprintln!(
                "formularly: could not start {}: {error}",
                target.display()
            );
            1
        }
    };
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn launcher_looks_for_the_sibling_program() {
        let dir = if cfg!(windows) { "C:\\Apps\\Formularly" } else { "/opt/formularly" };
        let current = Path::new(dir).join(if cfg!(windows) { "formularly.com" } else { "formularly-console" });
        let target = target_executable(&current);
        assert_eq!(target.parent(), current.parent());
        if cfg!(windows) {
            assert_eq!(target.file_name().unwrap(), "formularly.exe");
        } else {
            assert_eq!(target.file_name().unwrap(), "formularly");
        }
    }

    #[test]
    fn a_missing_target_still_uses_a_usable_relative_path() {
        let current = Path::new("formularly.com");
        let target = target_executable(current);
        assert_eq!(target.parent(), Some(Path::new("")));
        assert!(target.to_string_lossy().ends_with(if cfg!(windows) { "formularly.exe" } else { "formularly" }));
    }
}
