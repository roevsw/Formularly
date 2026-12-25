//! Cooperative stop flag set by Ctrl+C, a termination signal or a console
//! close event, so the shell can stop the local service and remove its
//! instance record before exiting.

use std::sync::atomic::{AtomicBool, Ordering};

static STOP: AtomicBool = AtomicBool::new(false);

pub fn stop_requested() -> bool {
    STOP.load(Ordering::SeqCst)
}

pub fn request_stop() {
    STOP.store(true, Ordering::SeqCst);
}

pub fn reset() {
    STOP.store(false, Ordering::SeqCst);
}

/// Install the process signal handler. Safe to call more than once.
pub fn install() {
    #[cfg(unix)]
    {
        extern "C" fn handle_signal(_signal: i32) {
            STOP.store(true, Ordering::SeqCst);
        }
        extern "C" {
            fn signal(signal: i32, handler: Option<extern "C" fn(i32)>) -> usize;
        }
        unsafe {
            // SIGHUP, SIGINT and SIGTERM on every Unix system Formularly runs on.
            signal(1, Some(handle_signal));
            signal(2, Some(handle_signal));
            signal(15, Some(handle_signal));
        }
    }
    #[cfg(windows)]
    {
        extern "system" {
            fn SetConsoleCtrlHandler(
                handler: Option<extern "system" fn(u32) -> i32>,
                add: i32,
            ) -> i32;
        }
        extern "system" fn console_handler(_event: u32) -> i32 {
            STOP.store(true, Ordering::SeqCst);
            1
        }
        unsafe {
            SetConsoleCtrlHandler(Some(console_handler), 1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stop_flag_is_sticky_until_reset() {
        reset();
        assert!(!stop_requested());
        request_stop();
        assert!(stop_requested());
        request_stop();
        assert!(stop_requested());
        reset();
        assert!(!stop_requested());
    }
}
