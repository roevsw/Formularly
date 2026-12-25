//! Editing session mode: an equation opened from an embedded object.
//!
//! When Word or PowerPoint activates an equation object, the OLE server
//! writes a private session directory (`request.json`, `equation.eqe`,
//! `preview.bin`) and starts
//!
//! ```text
//! formularly --open-object <session>/equation.eqe --ole-session <session> [--window]
//! ```
//!
//! This module reads the request, registers the session with the local editor
//! service, opens the editor window, waits until the editor has written
//! `result.json` into the session directory and prints the outcome. The OLE
//! server reads that result document and writes the updated payload, picture
//! and revision back into the object's streams.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::http;
use crate::serve::{discover_instance, open_native_window, InstanceState};
use formularly_ole::protocol::{OpenMode, SESSION_FORMAT, SESSION_VERSION};
use formularly_ole::session::{
    read_result, write_result, EditOutcome, EditRequest, EQUATION_FILE, REQUEST_FILE,
};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const OLE_SESSION_HELP: &str = "\
Open an equation that belongs to an embedded object and return the edit.

Usage:
  formularly --open-object <session>/equation.eqe --ole-session <session> [--window]

Options:
  --ole-session DIR     session directory holding request.json and equation.eqe
  --window              open the equation in a separate window (default: the request's mode)
  --mode panel|window   opening mode; overrides the mode recorded in the request
  --no-browser          prepare the session but do not open a window
  --print-url           print the editor address instead of opening a window
  --no-start            fail when the local service is not already running
  --port N              port used when starting the local service (0 picks a free port)
  --state-dir DIR       directory that holds the instance state file
  --timeout SECONDS     seconds to wait for the edit (default: 28800)
  --json                print one JSON result object
";

const EXIT_USAGE: i32 = 2;
const EXIT_NOT_RUNNING: i32 = 3;
const EXIT_DELIVERY: i32 = 4;
const EXIT_START: i32 = 5;
const EXIT_FAILED: i32 = 1;
/// The OLE server keeps one editing session open for eight hours; the session
/// process waits for the same span unless a shorter time is requested.
const DEFAULT_TIMEOUT_SECS: f64 = 8.0 * 60.0 * 60.0;
const POLL_INTERVAL: Duration = Duration::from_millis(120);
/// A service started for an editing session stops this long after the last
/// request. The editor page asks every two seconds (background tabs at least
/// once a minute), so the service stays while its window is open — copying,
/// saving and further edits keep working after Update — and ends by itself
/// once the window is closed.
const SESSION_SERVICE_IDLE_SECS: u64 = 150;

#[derive(Debug)]
struct SessionArgs {
    equation: PathBuf,
    dir: PathBuf,
    mode: String,
    no_browser: bool,
    print_url: bool,
    as_json: bool,
    no_start: bool,
    state_dir: Option<String>,
    port: u16,
    timeout: f64,
}

fn new_session_id() -> String {
    use sha2::Digest;
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let seed = format!("ole:{}:{}:{}", now.as_nanos(), std::process::id(), now.subsec_nanos());
    let digest = sha2::Sha256::digest(seed.as_bytes());
    let mut id = String::with_capacity(32);
    for byte in digest.iter().take(16) {
        id.push_str(&format!("{byte:02x}"));
    }
    id
}

fn parse_mode(value: &str) -> CliResult<String> {
    match OpenMode::parse(value) {
        Some(OpenMode::Panel) => Ok("panel".to_string()),
        Some(OpenMode::Window) => Ok("window".to_string()),
        None => Err(CliError::with_code(
            EXIT_USAGE,
            format!("--mode must be 'panel' or 'window', got {value:?}"),
        )),
    }
}

fn parse_args(args: &[String]) -> CliResult<SessionArgs> {
    let mut reader = ArgReader::new("open", args);
    let object = reader.value(&["--open-object", "--open-file"])?;
    let session_dir = reader.value(&["--ole-session"])?;
    let window = reader.flag(&["--window"])?;
    let mode = reader.value(&["--mode"])?;
    let no_browser = reader.flag(&["--no-browser", "--no-window"])?;
    let print_url = reader.flag(&["--print-url"])?;
    let as_json = reader.flag(&["--json"])?;
    let no_start = reader.flag(&["--no-start"])?;
    let state_dir = reader.value(&["--state-dir"])?;
    let port = match reader.value(&["--port"])? {
        Some(value) => value
            .parse::<u16>()
            .map_err(|_| CliError::usage(format!("--port must be a number, got {value:?}")))?,
        None => 0,
    };
    let timeout = match reader.value(&["--timeout"])? {
        Some(value) => value
            .parse::<f64>()
            .ok()
            .filter(|seconds| seconds.is_finite() && *seconds > 0.0)
            .ok_or_else(|| CliError::usage(format!("--timeout must be a positive number, got {value:?}")))?,
        None => DEFAULT_TIMEOUT_SECS,
    };
    let positionals = reader.positionals()?;
    reader.finish()?;
    let Some(dir) = session_dir else {
        return Err(CliError::usage("open: --ole-session needs a session directory"));
    };
    let equation = match (object, positionals.as_slice()) {
        (Some(path), []) => PathBuf::from(path),
        (None, [path]) => PathBuf::from(path),
        (None, []) => return Err(CliError::usage("open: provide the equation file of the session")),
        (Some(_), [extra, ..]) | (None, [extra, ..]) => {
            return Err(CliError::usage(format!("open: unexpected argument: {extra}")))
        }
    };
    if window {
        if let Some(value) = &mode {
            if parse_mode(value)? != "window" {
                return Err(CliError::usage("open: --window and --mode panel disagree"));
            }
        }
    }
    let mode = if window {
        "window".to_string()
    } else if let Some(value) = mode {
        parse_mode(&value)?
    } else {
        String::new()
    };
    Ok(SessionArgs {
        equation,
        dir: PathBuf::from(dir),
        mode,
        no_browser,
        print_url,
        as_json,
        no_start,
        state_dir,
        port,
        timeout,
    })
}

fn canonical(path: &Path) -> CliResult<PathBuf> {
    std::fs::canonicalize(path)
        .map_err(|error| CliError::with_code(EXIT_USAGE, format!("ole session: cannot open {}: {error}", path.display())))
}

/// Read `request.json` from the session directory and check that the opened
/// equation file belongs to it.
fn read_request(dir: &Path, equation: &Path) -> CliResult<(Value, EditRequest)> {
    let request_path = dir.join(REQUEST_FILE);
    let text = std::fs::read_to_string(&request_path).map_err(|error| {
        CliError::with_code(
            EXIT_USAGE,
            format!("ole session: cannot read {}: {error}", request_path.display()),
        )
    })?;
    let value: Value = serde_json::from_str(&text).map_err(|error| {
        CliError::with_code(
            EXIT_USAGE,
            format!("ole session: {} is not valid JSON: {error}", request_path.display()),
        )
    })?;
    if value.get("format").and_then(Value::as_str) != Some(SESSION_FORMAT) {
        return Err(CliError::with_code(
            EXIT_USAGE,
            format!("ole session: {} is not a Formularly editing request", request_path.display()),
        ));
    }
    if value.get("version").and_then(Value::as_u64) != Some(u64::from(SESSION_VERSION)) {
        return Err(CliError::with_code(
            EXIT_USAGE,
            format!("ole session: unsupported request version (expected {SESSION_VERSION})"),
        ));
    }
    let request = EditRequest::from_json(&value)
        .ok_or_else(|| CliError::with_code(EXIT_USAGE, "ole session: request.json has no equation payload"))?;
    let name = value
        .get("equationFile")
        .and_then(Value::as_str)
        .unwrap_or(EQUATION_FILE);
    if name.trim().is_empty() || name.contains('/') || name.contains('\\') || name == ".." || name == "." {
        return Err(CliError::with_code(EXIT_USAGE, "ole session: request.json names an invalid equation file"));
    }
    let expected = canonical(&dir.join(name))?;
    let opened = canonical(equation)?;
    if opened != expected {
        return Err(CliError::with_code(
            EXIT_USAGE,
            format!(
                "ole session: {} is not the equation file of the session ({})",
                equation.display(),
                expected.display()
            ),
        ));
    }
    Ok((value, request))
}

fn session_mode(args: &SessionArgs, request: &EditRequest) -> String {
    if !args.mode.is_empty() {
        return args.mode.clone();
    }
    match request.mode {
        OpenMode::Window => "window".to_string(),
        OpenMode::Panel => "panel".to_string(),
    }
}

fn api_call(
    method: &str,
    url: &str,
    token: Option<&str>,
    body: Option<&Value>,
    timeout: Duration,
) -> CliResult<(u16, Value)> {
    let payload = match body {
        Some(value) => serde_json::to_vec(value).unwrap_or_else(|_| b"{}".to_vec()),
        None => Vec::new(),
    };
    let auth = token.map(|value| format!("Bearer {value}"));
    let mut headers: Vec<(&str, &str)> = vec![("Accept", "application/json")];
    if body.is_some() {
        headers.push(("Content-Type", "application/json; charset=utf-8"));
    }
    if let Some(auth) = auth.as_deref() {
        headers.push(("Authorization", auth));
    }
    let (status, _, response) = http::request(method, url, &headers, &payload, timeout)
        .map_err(|error| CliError::with_code(EXIT_DELIVERY, error.message))?;
    let value: Value = serde_json::from_slice(&response).unwrap_or_else(|_| json!({}));
    Ok((status, value))
}

fn register_session(
    state: &InstanceState,
    session_id: &str,
    dir: &Path,
    mode: &str,
) -> CliResult<Value> {
    let body = json!({
        "session_id": session_id,
        "directory": dir.to_string_lossy(),
        "mode": mode,
    });
    let url = format!("{}/api/ole/sessions", state.base_url());
    let (status, value) = api_call("POST", &url, Some(&state.token), Some(&body), Duration::from_secs(10))?;
    if status == 200 && value.get("ok").and_then(Value::as_bool) == Some(true) {
        return Ok(value);
    }
    let code = value.get("code").and_then(Value::as_str).unwrap_or("http_error");
    let message = value
        .get("error")
        .and_then(Value::as_str)
        .unwrap_or("the local service rejected the editing session");
    let exit = if status >= 500 { EXIT_DELIVERY } else { EXIT_USAGE };
    Err(CliError::with_code(exit, format!("{code}: {message}")))
}

fn release_session(state: &InstanceState, session_id: &str) {
    let url = format!("{}/api/ole/sessions/{session_id}", state.base_url());
    let _ = api_call("DELETE", &url, Some(&state.token), None, Duration::from_secs(5));
}

fn status_name(outcome: &EditOutcome) -> &'static str {
    match outcome {
        EditOutcome::Updated { .. } => "saved",
        EditOutcome::Unchanged => "unchanged",
        EditOutcome::Cancelled => "cancelled",
        EditOutcome::Failed(_) => "failed",
    }
}

fn write_failure(dir: &Path, message: &str) {
    // A result that is already in place belongs to a finished edit; keep it.
    if read_result(dir).is_none() {
        let _ = write_result(dir, &EditOutcome::Failed(message.to_string()));
    }
}

fn report(args: &SessionArgs, session_id: &str, outcome: &EditOutcome, exit: i32) -> i32 {
    let status = status_name(outcome);
    if args.as_json {
        let mut value = json!({
            "ok": exit == 0,
            "status": status,
            "session_id": session_id,
            "equation": args.equation.to_string_lossy(),
            "result": args.dir.join(formularly_ole::session::RESULT_FILE).to_string_lossy(),
        });
        if let EditOutcome::Failed(message) = outcome {
            value["error"] = json!(message);
        }
        println!("{value}");
    } else if let EditOutcome::Failed(message) = outcome {
        eprintln!("formularly: {message}");
    } else if !args.print_url {
        println!("Formularly: equation {status}");
    }
    exit
}

/// Run one editing session. Returns the process exit code.
pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{OLE_SESSION_HELP}");
        return Ok(0);
    }
    let parsed = parse_args(args)?;
    let dir = canonical(&parsed.dir)?;
    if !dir.is_dir() {
        return Err(CliError::with_code(
            EXIT_USAGE,
            format!("ole session: {} is not a directory", parsed.dir.display()),
        ));
    }
    let (_request_value, request) = read_request(&dir, &parsed.equation)?;
    let session_id = new_session_id();
    let mode = session_mode(&parsed, &request);

    let mut state = discover_instance(parsed.state_dir.as_deref());
    let mut started_server = false;
    if state.is_none() {
        if parsed.no_start {
            write_failure(&dir, "Formularly is not running");
            return Err(CliError::with_code(
                EXIT_NOT_RUNNING,
                "Formularly is not running. Start Formularly first, or omit --no-start.",
            ));
        }
        match crate::open::start_detached_server(
            parsed.port,
            parsed.state_dir.as_deref(),
            20.0,
            Some(SESSION_SERVICE_IDLE_SECS),
        ) {
            Ok(started) => {
                state = Some(started);
                started_server = true;
            }
            Err(error) => {
                write_failure(&dir, &error.message);
                return Err(error);
            }
        }
    }
    let Some(state) = state else {
        write_failure(&dir, "the local Formularly service could not be reached");
        return Err(CliError::with_code(EXIT_START, "the local Formularly service could not be reached"));
    };
    run_registered(&parsed, &dir, &state, &session_id, &mode, started_server)
}

fn shutdown_instance(state: &InstanceState) {
    let url = format!("{}/api/shutdown", state.base_url());
    let _ = api_call("POST", &url, Some(&state.token), None, Duration::from_secs(3));
}

fn run_registered(
    parsed: &SessionArgs,
    dir: &Path,
    state: &InstanceState,
    session_id: &str,
    mode: &str,
    started_server: bool,
) -> CliResult<i32> {
    let registered = match register_session(state, session_id, dir, mode) {
        Ok(value) => value,
        Err(error) => {
            write_failure(dir, &error.message);
            return Err(error);
        }
    };
    let window_url = registered
        .get("window_url")
        .and_then(Value::as_str)
        .map(str::to_string)
        .unwrap_or_else(|| format!("{}://127.0.0.1:{}/?olesession={session_id}", state.scheme, state.port));
    if parsed.print_url {
        println!("{window_url}");
    } else if !parsed.no_browser {
        // The editor opens in Formularly's own application window; separate
        // window mode creates another window, panel mode uses the open one.
        let action = if mode == "window" {
            formularly_window_ipc::WindowAction::OpenNew
        } else {
            formularly_window_ipc::WindowAction::Open
        };
        if let Err(message) = open_native_window(&window_url, parsed.state_dir.as_deref(), action, started_server) {
            write_failure(dir, &message);
            release_session(state, session_id);
            if started_server {
                shutdown_instance(state);
            }
            return Err(CliError::with_code(
                crate::open::EXIT_START,
                format!("Could not open the Formularly window: {message}"),
            ));
        }
    }

    // A service this helper started for an editor window stays while the window
    // is open (it stops itself when idle); without a window it ends with the session.
    let window_opened = !parsed.print_url && !parsed.no_browser;
    let deadline = Instant::now() + Duration::from_secs_f64(parsed.timeout);
    let mut missed_pings = 0u32;
    let mut missing_request = 0u32;
    let mut last_ping = Instant::now();
    let request_file = dir.join(formularly_ole::session::REQUEST_FILE);
    let outcome = loop {
        if let Some(outcome) = read_result(dir) {
            break outcome;
        }
        // The OLE server removes its session folder when it lets go of the
        // object (the document closed, or the server ended). Nobody can receive
        // a result any more, so this helper ends instead of waiting for hours.
        if request_file.exists() {
            missing_request = 0;
        } else {
            missing_request += 1;
            if missing_request >= 2 {
                let message = "the document is no longer connected".to_string();
                release_session(state, session_id);
                if started_server && !window_opened {
                    shutdown_instance(state);
                }
                return Ok(report(parsed, session_id, &EditOutcome::Failed(message), EXIT_FAILED));
            }
        }
        if Instant::now() >= deadline {
            let message = "the equation editor did not finish in time".to_string();
            write_failure(dir, &message);
            release_session(state, session_id);
            if started_server && !window_opened {
                shutdown_instance(state);
            }
            return Ok(report(parsed, session_id, &EditOutcome::Failed(message), EXIT_FAILED));
        }
        if last_ping.elapsed() >= Duration::from_millis(500) {
            last_ping = Instant::now();
            if crate::serve::ping_instance(state, Duration::from_millis(300)) {
                missed_pings = 0;
            } else {
                missed_pings += 1;
                if missed_pings >= 2 {
                    // The server behind the editor is gone: end the session
                    // process so no editor helper stays behind.
                    let message = "the document is no longer connected".to_string();
                    write_failure(dir, &message);
                    return Ok(report(parsed, session_id, &EditOutcome::Failed(message), EXIT_FAILED));
                }
            }
        }
        std::thread::sleep(POLL_INTERVAL);
    };
    release_session(state, session_id);
    if started_server && !window_opened {
        shutdown_instance(state);
    }
    let exit = match &outcome {
        EditOutcome::Failed(_) => EXIT_FAILED,
        _ => 0,
    };
    Ok(report(parsed, session_id, &outcome, exit))
}

/// True when the argument list asks for an editing session.
pub fn wants_session(args: &[String]) -> bool {
    args.iter().any(|arg| arg == "--ole-session" || arg.starts_with("--ole-session="))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("formularly-ole-session-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn sample_request(dir: &Path) -> EditRequest {
        let payload = json!({
            "format": "formularly-equation",
            "version": 1,
            "id": "eq_0123456789AB",
            "rev": 3,
            "kind": "inline",
            "ast": {"version": 1, "type": "math", "style": "inline", "children": []},
            "latex": "x^2 + 1",
        });
        let request = EditRequest {
            equation_id: "eq_0123456789AB".to_string(),
            rev: 3,
            kind: "inline".to_string(),
            payload_json: payload.to_string(),
            preview: Some(vec![0xD7, 0xCD, 0xC6, 0x9A, 1, 2, 3, 4]),
            preview_kind: formularly_ole::protocol::PreviewKind::Wmf,
            mode: OpenMode::Panel,
            width_pt: Some(80.0),
            height_pt: Some(20.0),
            baseline_pt: Some(6.0),
            container_app: Some("Microsoft Word".to_string()),
            container_obj: None,
        };
        formularly_ole::session::prepare_session(dir, &request).unwrap();
        request
    }

    fn list(items: &[&str]) -> Vec<String> {
        items.iter().map(|item| item.to_string()).collect()
    }

    #[test]
    fn parses_the_options_the_ole_server_uses() {
        let dir = temp_dir("parse");
        let eqe = dir.join(EQUATION_FILE);
        std::fs::write(&eqe, "{}").unwrap();
        let args = list(&[
            "--open-object",
            eqe.to_str().unwrap(),
            "--ole-session",
            dir.to_str().unwrap(),
            "--window",
            "--json",
            "--timeout",
            "30",
        ]);
        let parsed = parse_args(&args).unwrap();
        assert_eq!(parsed.equation, eqe);
        assert_eq!(parsed.dir, dir);
        assert_eq!(parsed.mode, "window");
        assert!(parsed.as_json);
        assert_eq!(parsed.timeout, 30.0);
        assert!(!parsed.no_browser);

        // The equation path may also be a positional argument.
        let parsed = parse_args(&list(&[eqe.to_str().unwrap(), "--ole-session", dir.to_str().unwrap()])).unwrap();
        assert_eq!(parsed.equation, eqe);
        assert_eq!(parsed.mode, "");
        assert_eq!(parsed.timeout, DEFAULT_TIMEOUT_SECS);

        let parsed = parse_args(&list(&[
            "--open-object",
            eqe.to_str().unwrap(),
            "--ole-session",
            dir.to_str().unwrap(),
            "--mode",
            "panel",
            "--no-browser",
        ]))
        .unwrap();
        assert_eq!(parsed.mode, "panel");
        assert!(parsed.no_browser);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn rejects_incomplete_or_conflicting_options() {
        let dir = temp_dir("reject");
        let eqe = dir.join(EQUATION_FILE);
        std::fs::write(&eqe, "{}").unwrap();
        assert_eq!(
            parse_args(&list(&["--ole-session", dir.to_str().unwrap()])).unwrap_err().code,
            EXIT_USAGE
        );
        assert!(parse_args(&list(&[eqe.to_str().unwrap()])).is_err());
        let conflict = list(&[
            "--open-object",
            eqe.to_str().unwrap(),
            "--ole-session",
            dir.to_str().unwrap(),
            "--window",
            "--mode",
            "panel",
        ]);
        assert!(parse_args(&conflict).unwrap_err().message.contains("disagree"));
        let bad_mode = list(&[
            "--open-object",
            eqe.to_str().unwrap(),
            "--ole-session",
            dir.to_str().unwrap(),
            "--mode",
            "fullscreen",
        ]);
        assert!(parse_args(&bad_mode).unwrap_err().message.contains("--mode must be"));
        let bad_timeout = list(&[
            "--open-object",
            eqe.to_str().unwrap(),
            "--ole-session",
            dir.to_str().unwrap(),
            "--timeout",
            "0",
        ]);
        assert!(parse_args(&bad_timeout).unwrap_err().message.contains("--timeout"));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn reads_the_request_and_checks_the_equation_file() {
        let dir = temp_dir("request");
        sample_request(&dir);
        let eqe = dir.join(EQUATION_FILE);
        let (value, request) = read_request(&dir, &eqe).unwrap();
        assert_eq!(value["format"], SESSION_FORMAT);
        assert_eq!(request.equation_id, "eq_0123456789AB");
        assert_eq!(request.rev, 3);

        // A file outside the session is refused.
        let other = dir.parent().unwrap().join(format!("other-{}.eqe", std::process::id()));
        std::fs::write(&other, "{}").unwrap();
        let error = read_request(&dir, &other).unwrap_err();
        assert_eq!(error.code, EXIT_USAGE);
        assert!(error.message.contains("is not the equation file of the session"));
        let _ = std::fs::remove_file(&other);

        // A missing request is a usage error.
        let empty = temp_dir("empty");
        let err = read_request(&empty, &empty.join(EQUATION_FILE)).unwrap_err();
        assert!(err.message.contains("cannot read"));
        let _ = std::fs::remove_dir_all(&empty);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn session_mode_comes_from_the_request_unless_overridden() {
        let dir = temp_dir("mode");
        let request = sample_request(&dir);
        let mut args = parse_args(&list(&[
            "--open-object",
            dir.join(EQUATION_FILE).to_str().unwrap(),
            "--ole-session",
            dir.to_str().unwrap(),
        ]))
        .unwrap();
        assert_eq!(session_mode(&args, &request), "panel");
        args.mode = "window".to_string();
        assert_eq!(session_mode(&args, &request), "window");
        let mut window_request = request.clone();
        window_request.mode = OpenMode::Window;
        args.mode = String::new();
        assert_eq!(session_mode(&args, &window_request), "window");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn session_ids_are_thirty_two_hex_characters() {
        let id = new_session_id();
        assert_eq!(id.len(), 32);
        assert!(id.chars().all(|ch| ch.is_ascii_hexdigit()));
        assert_ne!(id, new_session_id());
    }

    #[test]
    fn wants_session_detects_the_option_in_both_forms() {
        assert!(wants_session(&list(&["eq.eqe", "--ole-session", "dir"])));
        assert!(wants_session(&list(&["--ole-session=dir"])));
        assert!(!wants_session(&list(&["eq.eqe", "--window"])));
    }
}
