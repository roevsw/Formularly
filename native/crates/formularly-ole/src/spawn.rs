//! Starting background processes (the local server and the equation editor)
//! without leaking handles or console windows.

use std::io;
use std::path::Path;

/// A background process started by [`spawn_background`].
pub struct BackgroundChild {
    inner: imp::Child,
}

impl BackgroundChild {
    /// Process identifier of the child.
    pub fn pid(&self) -> u32 {
        self.inner.pid()
    }

    /// The exit code once the process has ended, or `None` while it runs.
    pub fn exit_code(&mut self) -> Option<u32> {
        self.inner.exit_code()
    }

    /// Stop the process.
    pub fn terminate(&mut self) {
        self.inner.terminate();
    }
}

/// Start `program` in the background.
///
/// `args` are passed as separate arguments, `envs` are added to the inherited
/// environment, and stdout and stderr go to `log_path` when given (or to the
/// null device). On Windows the child inherits only its own standard handles:
/// pipes and files opened by the caller stay private to the caller, so a
/// detached server cannot keep a parent's output pipes or log files open.
pub fn spawn_background(
    program: &Path,
    args: &[String],
    envs: &[(&str, &str)],
    log_path: Option<&Path>,
    hide_window: bool,
) -> io::Result<BackgroundChild> {
    Ok(BackgroundChild {
        inner: imp::spawn(program, args, envs, log_path, hide_window)?,
    })
}

#[cfg(not(windows))]
mod imp {
    use super::*;
    use std::process::{Child as ProcessChild, Command, Stdio};

    pub struct Child {
        process: ProcessChild,
    }

    pub fn spawn(
        program: &Path,
        args: &[String],
        envs: &[(&str, &str)],
        log_path: Option<&Path>,
        _hide_window: bool,
    ) -> io::Result<Child> {
        let mut command = Command::new(program);
        command.args(args);
        for (name, value) in envs {
            command.env(name, value);
        }
        command.stdin(Stdio::null());
        match log_path {
            Some(path) => {
                let log = std::fs::OpenOptions::new().create(true).append(true).open(path)?;
                let copy = log.try_clone()?;
                command.stdout(copy).stderr(log);
            }
            None => {
                command.stdout(Stdio::null()).stderr(Stdio::null());
            }
        }
        Ok(Child { process: command.spawn()? })
    }

    impl Child {
        pub fn pid(&self) -> u32 {
            self.process.id()
        }

        pub fn exit_code(&mut self) -> Option<u32> {
            self.process
                .try_wait()
                .ok()
                .flatten()
                .and_then(|status| status.code().map(|code| code as u32))
        }

        pub fn terminate(&mut self) {
            let _ = self.process.kill();
            let _ = self.process.wait();
        }
    }
}

#[cfg(windows)]
mod imp {
    pub use crate::win::spawn::{spawn, Child};
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    #[test]
    fn child_writes_to_the_log_and_reports_its_exit_code() {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("formularly-spawn-test-{}-{nanos}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let log = dir.join("child.log");
        let args = vec!["-c".to_string(), "printf '%s' \"$FORMULARLY_SPAWN_TEST\"".to_string()];
        let mut child = spawn_background(
            Path::new("/bin/sh"),
            &args,
            &[("FORMULARLY_SPAWN_TEST", "ok")],
            Some(&log),
            true,
        )
        .unwrap();
        assert!(child.pid() > 0);
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
        let mut code = None;
        while std::time::Instant::now() < deadline {
            if let Some(finished) = child.exit_code() {
                code = Some(finished);
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        assert_eq!(code, Some(0));
        assert_eq!(std::fs::read_to_string(&log).unwrap(), "ok");
        let _ = std::fs::remove_dir_all(&dir);
    }
}
