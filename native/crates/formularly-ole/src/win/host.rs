//! Default editor host: opens the equation in Formularly and waits for the
//! result file in the session directory.

use crate::protocol::OpenMode;
use crate::session::{self, EditOutcome, EditRequest, EditorHost, RESULT_FILE};
use std::fs;
use std::path::PathBuf;
use std::thread::sleep;
use std::time::{Duration, Instant};

/// Launches the Formularly application on a session document and waits for
/// the editor to write `result.json` (or exit without saving).
pub struct LaunchEditorHost {
    pub app_exe: Option<PathBuf>,
    pub edit_timeout: Duration,
    pub poll_interval: Duration,
    pub exit_grace: Duration,
}

impl LaunchEditorHost {
    pub fn new(app_exe: Option<PathBuf>, edit_timeout: Duration, poll_interval: Duration) -> Self {
        Self {
            app_exe,
            edit_timeout,
            poll_interval,
            exit_grace: Duration::from_secs(3),
        }
    }

    fn resolve_exe(&self) -> Option<PathBuf> {
        if let Some(exe) = &self.app_exe {
            return Some(exe.clone());
        }
        if let Ok(from_env) = std::env::var("FORMULARLY_EXE") {
            if !from_env.trim().is_empty() {
                return Some(PathBuf::from(from_env));
            }
        }
        std::env::current_exe().ok()
    }
}

fn result_in(dir: &std::path::Path) -> Option<EditOutcome> {
    let bytes = fs::read(dir.join(RESULT_FILE)).ok()?;
    match serde_json::from_slice::<serde_json::Value>(&bytes) {
        Ok(value) => Some(session::parse_result_value(&value, dir)),
        Err(error) => Some(EditOutcome::Failed(format!("result.json is not valid JSON: {error}"))),
    }
}

impl EditorHost for LaunchEditorHost {
    fn open(&self, request: &EditRequest, pump: &mut dyn FnMut()) -> EditOutcome {
        // Without a caller for live updates, the last update stands in for a
        // final outcome that only says the editor closed.
        let mut last_update: Option<EditOutcome> = None;
        let outcome = self.open_live(request, pump, &mut |update| last_update = Some(update));
        match (outcome, last_update) {
            (EditOutcome::Unchanged | EditOutcome::Cancelled, Some(update)) => update,
            (outcome, _) => outcome,
        }
    }

    fn open_live(
        &self,
        request: &EditRequest,
        pump: &mut dyn FnMut(),
        on_update: &mut dyn FnMut(EditOutcome),
    ) -> EditOutcome {
        let dir = match session::new_session_dir() {
            Ok(dir) => dir,
            Err(error) => {
                return EditOutcome::Failed(format!(
                    "could not create an editing session: {error}"
                ))
            }
        };
        let eqe = match session::prepare_session(&dir, request) {
            Ok(path) => path,
            Err(error) => {
                session::cleanup_session(&dir);
                return EditOutcome::Failed(format!("could not write the session files: {error}"));
            }
        };
        let Some(exe) = self.resolve_exe() else {
            session::cleanup_session(&dir);
            return EditOutcome::Failed("the Formularly executable was not found".to_string());
        };
        let mut args = vec![
            "--open-object".to_string(),
            eqe.to_string_lossy().into_owned(),
            "--ole-session".to_string(),
            dir.to_string_lossy().into_owned(),
        ];
        if request.mode == OpenMode::Window {
            args.push("--window".to_string());
        }
        // The editor inherits only its own standard handles: the server's COM
        // objects and any pipes stay private to the server process.
        let mut child = match crate::spawn_background(&exe, &args, &[], None, true) {
            Ok(child) => child,
            Err(error) => {
                session::cleanup_session(&dir);
                return EditOutcome::Failed(format!(
                    "could not start {}: {error}",
                    exe.display()
                ));
            }
        };
        let mut deadline = Instant::now() + self.edit_timeout;
        let mut malformed_since: Option<Instant> = None;
        let mut exited_since: Option<Instant> = None;
        loop {
            pump();
            // Updates sent while the editor stays open go to the document at
            // once; the user can keep editing and update again any time.
            for update in session::take_updates(&dir) {
                deadline = Instant::now() + self.edit_timeout;
                on_update(update);
            }
            if let Some(outcome) = result_in(&dir) {
                let settled = match &outcome {
                    EditOutcome::Failed(message) if message.contains("not valid JSON") => {
                        let since = *malformed_since.get_or_insert_with(Instant::now);
                        since.elapsed() > Duration::from_secs(2)
                    }
                    _ => true,
                };
                if settled {
                    let _ = child.exit_code();
                    for update in session::take_updates(&dir) {
                        on_update(update);
                    }
                    session::cleanup_session(&dir);
                    return outcome;
                }
            } else {
                malformed_since = None;
            }
            if exited_since.is_none() {
                if child.exit_code().is_some() {
                    exited_since = Some(Instant::now());
                }
            }
            if let Some(exited_at) = exited_since {
                // The editor process closed. A forwarded instance may still
                // write the result for a moment; after a short grace period
                // no result means the user closed the editor without saving.
                if exited_at.elapsed() >= self.exit_grace {
                    for update in session::take_updates(&dir) {
                        on_update(update);
                    }
                    let outcome = result_in(&dir).unwrap_or(EditOutcome::Cancelled);
                    session::cleanup_session(&dir);
                    return outcome;
                }
            }
            if Instant::now() >= deadline {
                child.terminate();
                session::cleanup_session(&dir);
                return EditOutcome::Failed(
                    "the equation editor did not finish in time".to_string(),
                );
            }
            sleep(self.poll_interval);
        }
    }
}
