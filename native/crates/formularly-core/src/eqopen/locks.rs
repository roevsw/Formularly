//! Advisory per-user file locks for the single-instance guard and replay guard.
//!
//! Uses the operating system's advisory file lock (`flock` on POSIX,
//! `LockFileEx` on Windows), so the same code elects the primary instance on
//! every supported system.  Locks are released by the operating system when
//! the process exits, which keeps a crash from blocking later starts.

use std::fs::{File, OpenOptions};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

pub struct FileLock {
    path: PathBuf,
    timeout: Duration,
    poll: Duration,
    file: Option<File>,
    locked: bool,
}

impl FileLock {
    pub fn new(path: impl Into<PathBuf>, timeout: f64, poll: f64) -> Self {
        Self {
            path: path.into(),
            timeout: Duration::from_secs_f64(timeout.max(0.0)),
            poll: Duration::from_secs_f64(poll.max(0.005)),
            file: None,
            locked: false,
        }
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn locked(&self) -> bool {
        self.locked
    }

    /// Try to take the lock, waiting up to `timeout` seconds.
    pub fn acquire(&mut self) -> bool {
        if self.locked {
            return true;
        }
        if let Some(parent) = self.path.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        let mut options = OpenOptions::new();
        options.read(true).write(true).create(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let file = match options.open(&self.path) {
            Ok(file) => file,
            Err(_) => return false,
        };
        let deadline = Instant::now() + self.timeout;
        loop {
            match file.try_lock() {
                Ok(()) => {
                    self.file = Some(file);
                    self.locked = true;
                    return true;
                }
                Err(_) => {
                    if Instant::now() >= deadline {
                        return false;
                    }
                    std::thread::sleep(self.poll);
                }
            }
        }
    }

    pub fn release(&mut self) {
        if let Some(file) = self.file.take() {
            let _ = file.unlock();
            self.locked = false;
        }
    }
}

impl Drop for FileLock {
    fn drop(&mut self) {
        self.release();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn second_lock_on_same_file_waits_and_times_out() {
        let dir = std::env::temp_dir().join(format!("formularly-lock-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("run.lock");
        let mut first = FileLock::new(&path, 0.0, 0.01);
        assert!(first.acquire());
        assert!(first.locked());
        let mut second = FileLock::new(&path, 0.05, 0.01);
        assert!(!second.acquire());
        first.release();
        assert!(!first.locked());
        assert!(second.acquire());
        second.release();
        drop(first);
        let _ = std::fs::remove_dir_all(&dir);
    }
}
