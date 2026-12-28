//! `formularly open` — deliver an equation file or `formularly://` address to
//! a running Formularly window, starting the local server when needed.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::http::{parse_query, request};
use crate::paths;
use crate::serve::{browser_suppressed, discover_instance, open_native_window, ping_instance, read_instance_state, InstanceState};
use serde_json::{json, Value};
use sha2::Digest;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const OPEN_HELP: &str = "\
Open an equation in a running Formularly window, or start Formularly first.

Usage:
  formularly open <file|formularly://address> [options]

Options:
  --mode panel|window   panel loads in the existing window; window opens a new window
  --window              same as --mode window
  --origin LABEL        label recorded with the request (for example word)
  --no-start            fail when Formularly is not already running
  --port N              port used when starting Formularly (0 picks a free port)
  --state-dir DIR       directory that holds the instance state file
  --timeout SECONDS     seconds to wait for a started server (default: 20)
  --print-url           print the address instead of opening a window
  --no-browser          never open a browser window
  --json                print one JSON result object
";

const EXIT_USAGE: i32 = 2;
const EXIT_NOT_RUNNING: i32 = 3;
const EXIT_DELIVERY: i32 = 4;
pub(crate) const EXIT_START: i32 = 5;
const ALLOWED_EXTENSIONS: [&str; 8] = ["eqe", "fqeq", "json", "tex", "latex", "txt", "mml", "xml"];

fn random_request_id() -> String {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let seed = format!("{}:{}:{}", now.as_nanos(), std::process::id(), now.subsec_nanos());
    let digest = sha2::Sha256::digest(seed.as_bytes());
    let mut out = String::new();
    for byte in digest.iter().take(16) {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

fn validate_document_path(text: &str, base_dir: Option<&std::path::Path>) -> CliResult<String> {
    let raw = text.trim();
    let path = std::path::Path::new(raw);
    let joined = if path.is_absolute() {
        path.to_path_buf()
    } else if let Some(base) = base_dir {
        base.join(path)
    } else {
        std::env::current_dir()
            .map_err(|error| CliError::with_code(EXIT_USAGE, format!("cannot read working directory: {error}")))?
            .join(path)
    };
    let resolved = std::fs::canonicalize(&joined)
        .map_err(|error| CliError::with_code(EXIT_USAGE, format!("file not found: {raw}: {error}")))?;
    if !resolved.is_file() {
        return Err(CliError::with_code(EXIT_USAGE, format!("not a file: {raw}")));
    }
    let extension = resolved
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if !ALLOWED_EXTENSIONS.contains(&extension.as_str()) {
        return Err(CliError::with_code(
            EXIT_USAGE,
            format!("unsupported file type: .{extension} (expected .eqe, .fqeq, .json, .tex, .latex, .txt, .mml or .xml)"),
        ));
    }
    let size = std::fs::metadata(&resolved).map(|meta| meta.len()).unwrap_or(0);
    if size > 5 * 1024 * 1024 {
        return Err(CliError::with_code(EXIT_USAGE, "the document is too large (limit 5 MiB)"));
    }
    Ok(resolved.to_string_lossy().to_string())
}

struct OpenRequest {
    path: String,
    mode: String,
    title: String,
    origin: String,
    request_id: Option<String>,
    /// A signed open token from `formularly://open?token=fq1...`.
    direct_token: Option<String>,
    /// An equation id from `formularly://equation/<id>` or `formularly://open?id=`.
    equation_id: Option<String>,
    document: Option<String>,
    rev: Option<i64>,
}

fn token_shape_ok(token: &str) -> bool {
    let mut parts = token.split('.');
    matches!(
        (parts.next(), parts.next(), parts.next(), parts.next()),
        (Some("fq1"), Some(payload), Some(signature), None)
            if !payload.is_empty()
                && !signature.is_empty()
                && payload.chars().all(|ch| ch.is_ascii_alphanumeric() || ch == '-' || ch == '_')
                && signature.chars().all(|ch| ch.is_ascii_alphanumeric() || ch == '-' || ch == '_')
    )
}

fn equation_id_ok(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= 64
        && !id.contains("..")
        && id.chars().next().map(|ch| ch.is_ascii_alphanumeric()).unwrap_or(false)
        && id
            .chars()
            .all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, '_' | '.' | ':' | '-'))
}

fn parse_formularly_url(url: &str, default_mode: Option<&str>, state_dir: Option<&str>) -> CliResult<OpenRequest> {
    let Some(rest) = url.strip_prefix("formularly://") else {
        return Err(CliError::with_code(EXIT_USAGE, "expected a formularly:// address"));
    };
    let (authority, query) = match rest.split_once('?') {
        Some((authority, query)) => (authority, query),
        None => (rest, ""),
    };
    let authority = authority.trim_end_matches('/');
    let action = authority.to_ascii_lowercase();
    let mut mode: Option<String> = None;
    let mut title = String::new();
    let mut origin = String::new();
    let mut request_id = None;

    // Static equation marker: formularly://equation/<id>?doc=...&rev=...&mode=...
    if let Some(id) = authority.strip_prefix("equation/").or_else(|| authority.strip_prefix("equation")) {
        let id = id.trim_start_matches('/');
        if !equation_id_ok(id) {
            return Err(CliError::with_code(EXIT_USAGE, "Invalid equation id in formularly://equation link"));
        }
        let params = parse_query(query);
        let mut document = None;
        let mut rev = None;
        for (key, value) in params {
            match key.as_str() {
                "doc" | "document" => document = Some(value),
                "rev" => {
                    rev = Some(value.parse::<i64>().map_err(|_| {
                        CliError::with_code(EXIT_USAGE, "Parameter 'rev' must be an integer")
                    })?);
                }
                "mode" => mode = Some(value),
                "title" => title = value,
                "origin" => origin = value,
                other => {
                    return Err(CliError::with_code(
                        EXIT_USAGE,
                        format!("Unknown parameter: {other}"),
                    ))
                }
            }
        }
        let mode = mode
            .or_else(|| default_mode.map(str::to_string))
            .unwrap_or_else(|| "panel".to_string())
            .to_ascii_lowercase();
        if mode != "panel" && mode != "window" {
            return Err(CliError::with_code(
                EXIT_USAGE,
                format!("Unknown mode {mode:?}; expected 'panel' or 'window'"),
            ));
        }
        return Ok(OpenRequest {
            path: String::new(),
            mode,
            title,
            origin,
            request_id,
            direct_token: None,
            equation_id: Some(id.to_string()),
            document,
            rev,
        });
    }

    if action != "edit" && action != "open" {
        return Err(CliError::with_code(
            EXIT_USAGE,
            format!("unknown action {authority:?}; expected edit, open or equation"),
        ));
    }
    if query.is_empty() {
        return Err(CliError::with_code(EXIT_USAGE, "Missing 'file' parameter"));
    }
    let params = parse_query(query);
    let mut file: Option<String> = None;
    let mut data: Option<String> = None;
    let mut name: Option<String> = None;
    let mut base64_data = false;
    let mut token: Option<String> = None;
    let mut equation_id: Option<String> = None;
    let mut id_value: Option<String> = None;
    let mut document: Option<String> = None;
    let mut rev: Option<i64> = None;
    for (key, value) in params {
        match key.as_str() {
            "file" | "path" => file = Some(value),
            "data" | "latex" | "tex" => {
                data = Some(value);
                if name.is_none() {
                    name = Some("equation.tex".to_string());
                }
            }
            "name" => name = Some(value),
            "b64" => base64_data = value == "1" || value.eq_ignore_ascii_case("true"),
            "mode" => mode = Some(value),
            "title" => title = value,
            "origin" => origin = value,
            "id" => id_value = Some(value),
            "token" if action == "open" && file.is_none() && data.is_none() => token = Some(value),
            "doc" | "document" => document = Some(value),
            "rev" => rev = Some(value.parse::<i64>().map_err(|_| {
                CliError::with_code(EXIT_USAGE, "Parameter 'rev' must be an integer")
            })?),
            other => {
                return Err(CliError::with_code(
                    EXIT_USAGE,
                    format!("Unknown parameter: {other}"),
                ))
            }
        }
    }
    if let Some(value) = id_value {
        let looks_hex32 = value.len() == 32 && value.chars().all(|ch| ch.is_ascii_hexdigit());
        if action == "open" && file.is_none() && data.is_none() && !looks_hex32 {
            equation_id = Some(value);
        } else {
            request_id = Some(value);
        }
    }
    let mode = mode
        .or_else(|| default_mode.map(str::to_string))
        .unwrap_or_else(|| "panel".to_string())
        .to_ascii_lowercase();
    if mode != "panel" && mode != "window" {
        return Err(CliError::with_code(
            EXIT_USAGE,
            format!("Unknown mode {mode:?}; expected 'panel' or 'window'"),
        ));
    }
    if let Some(token) = token {
        if !token_shape_ok(&token) {
            return Err(CliError::with_code(EXIT_USAGE, "Invalid open token"));
        }
        return Ok(OpenRequest {
            path: String::new(),
            mode,
            title,
            origin,
            request_id,
            direct_token: Some(token),
            equation_id: None,
            document,
            rev,
        });
    }
    if let Some(id) = equation_id {
        if !equation_id_ok(&id) {
            return Err(CliError::with_code(EXIT_USAGE, "Invalid equation id"));
        }
        return Ok(OpenRequest {
            path: String::new(),
            mode,
            title,
            origin,
            request_id,
            direct_token: None,
            equation_id: Some(id),
            document,
            rev,
        });
    }
    let path = if let Some(file) = file {
        validate_document_path(&file, None)?
    } else if let Some(data) = data {
        // Data links carry the equation text inline; store it in the runtime
        // directory so the running window can load it like any other file.
        let bytes = if base64_data {
            use base64::Engine as _;
            base64::engine::general_purpose::STANDARD
                .decode(data.as_bytes())
                .map_err(|error| CliError::with_code(EXIT_USAGE, format!("invalid base64 data: {error}")))?
        } else {
            data.into_bytes()
        };
        let dir = paths::runtime_dir(state_dir).join("incoming");
        std::fs::create_dir_all(&dir)
            .map_err(|error| CliError::with_code(EXIT_START, format!("cannot create {}: {error}", dir.display())))?;
        let file_name = name.unwrap_or_else(|| "equation.tex".to_string());
        let safe_name: String = file_name
            .chars()
            .map(|ch| if ch.is_ascii_alphanumeric() || ch == '.' || ch == '-' || ch == '_' { ch } else { '_' })
            .collect();
        let target = dir.join(format!("{}-{}", random_request_id(), safe_name));
        std::fs::write(&target, &bytes)
            .map_err(|error| CliError::with_code(EXIT_START, format!("cannot write {}: {error}", target.display())))?;
        validate_document_path(&target.to_string_lossy(), None)?
    } else {
        return Err(CliError::with_code(EXIT_USAGE, "Missing 'file' parameter"));
    };
    if let Some(id) = &request_id {
        if id.len() != 32 || !id.chars().all(|ch| ch.is_ascii_hexdigit()) {
            return Err(CliError::with_code(EXIT_USAGE, "Parameter 'id' must be 32 hexadecimal characters"));
        }
    }
    Ok(OpenRequest {
        path,
        mode,
        title,
        origin,
        request_id,
        direct_token: None,
        equation_id: None,
        document: None,
        rev: None,
    })
}

fn build_request(
    target: &str,
    mode_override: Option<&str>,
    origin_override: &str,
    state_dir: Option<&str>,
) -> CliResult<OpenRequest> {
    let mut text = target.trim().to_string();
    if text.len() >= 2 && text.starts_with('"') && text.ends_with('"') {
        text = text[1..text.len() - 1].trim().to_string();
    }
    if text.is_empty() {
        return Err(CliError::with_code(EXIT_USAGE, "No equation address or file was given"));
    }
    let mut request = if text.to_ascii_lowercase().starts_with("formularly:") {
        parse_formularly_url(&text, mode_override, state_dir)?
    } else if let Some(rest) = text.strip_prefix("file://") {
        let raw = format!("file://{rest}");
        let decoded = crate::handoff::file_url_path(&raw)
            .map_err(|error| CliError::with_code(EXIT_USAGE, error.message))?;
        OpenRequest {
            path: validate_document_path(&decoded, None)?,
            mode: "panel".to_string(),
            title: String::new(),
            origin: String::new(),
            request_id: None,
            direct_token: None,
            equation_id: None,
            document: None,
            rev: None,
        }
    } else {
        OpenRequest {
            path: validate_document_path(&text, None)?,
            mode: "panel".to_string(),
            title: String::new(),
            origin: String::new(),
            request_id: None,
            direct_token: None,
            equation_id: None,
            document: None,
            rev: None,
        }
    };
    if let Some(mode) = mode_override {
        let mode = mode.to_ascii_lowercase();
        if mode != "panel" && mode != "window" {
            return Err(CliError::with_code(EXIT_USAGE, "mode must be panel or window"));
        }
        request.mode = mode;
    }
    if !origin_override.trim().is_empty() {
        request.origin = origin_override.trim().chars().take(40).collect();
    }
    Ok(request)
}

/// Start a background service. With `exit_when_idle` the service stops by
/// itself once no page or helper has asked it anything for that many seconds.
pub(crate) fn start_detached_server(
    port: u16,
    state_dir: Option<&str>,
    timeout: f64,
    exit_when_idle: Option<u64>,
) -> CliResult<InstanceState> {
    let exe = std::env::current_exe()
        .map_err(|error| CliError::with_code(EXIT_START, format!("cannot locate the formularly executable: {error}")))?;
    let base = paths::runtime_dir(state_dir);
    std::fs::create_dir_all(&base)
        .map_err(|error| CliError::with_code(EXIT_START, format!("cannot create {}: {error}", base.display())))?;
    let log_path = base.join("server.log");
    let base_text = base.to_string_lossy().into_owned();
    let mut args: Vec<String> = vec![
        "serve".to_string(),
        "--host".to_string(),
        "127.0.0.1".to_string(),
        "--port".to_string(),
        port.to_string(),
        "--quiet".to_string(),
    ];
    if let Some(secs) = exit_when_idle {
        args.push("--exit-when-idle".to_string());
        args.push(secs.to_string());
    }
    // The detached server inherits only its own log file, never the pipes or
    // files of the process that started it.
    let mut child = formularly_ole::spawn_background(
        &exe,
        &args,
        &[("FORMULARLY_RUNTIME_DIR", base_text.as_str())],
        Some(&log_path),
        true,
    )
    .map_err(|error| CliError::with_code(EXIT_START, format!("Could not start Formularly: {error}")))?;
    let deadline = Instant::now() + Duration::from_secs_f64(timeout.max(0.5));
    while Instant::now() < deadline {
        if let Some(code) = child.exit_code() {
            return Err(CliError::with_code(
                EXIT_START,
                format!("Formularly exited during startup (exit code {code}); see {}", log_path.display()),
            ));
        }
        if let Some(state) = read_instance_state(state_dir) {
            if ping_instance(&state, Duration::from_millis(500)) {
                return Ok(state);
            }
        }
        std::thread::sleep(Duration::from_millis(120));
    }
    child.terminate();
    Err(CliError::with_code(
        EXIT_START,
        format!("Formularly did not start within {:.0}s; see {}", timeout, log_path.display()),
    ))
}

fn post_open(state: &InstanceState, open: &OpenRequest) -> CliResult<Value> {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0) as i64;
    let request_id = open.request_id.clone().unwrap_or_else(random_request_id);
    let mut body = serde_json::Map::new();
    body.insert("request_id".to_string(), json!(request_id));
    body.insert("path".to_string(), json!(open.path));
    body.insert("mode".to_string(), json!(open.mode));
    body.insert("issued_at".to_string(), json!(now));
    if !open.title.is_empty() {
        body.insert("title".to_string(), json!(open.title));
    }
    if !open.origin.is_empty() {
        body.insert("origin".to_string(), json!(open.origin));
    }
    let payload = serde_json::to_vec(&Value::Object(body)).unwrap_or_else(|_| b"{}".to_vec());
    let url = format!("{}/api/handoff/open", state.base_url());
    let auth = format!("Bearer {}", state.token);
    let (status, _, response_body) = request(
        "POST",
        &url,
        &[
            ("Authorization", &auth),
            ("Content-Type", "application/json; charset=utf-8"),
            ("Accept", "application/json"),
        ],
        &payload,
        Duration::from_secs(5),
    )
    .map_err(|error| CliError::with_code(EXIT_DELIVERY, error.message))?;
    let value: Value = serde_json::from_slice(&response_body).unwrap_or_else(|_| json!({}));
    if status == 200 && value.get("ok").and_then(Value::as_bool) == Some(true) {
        return Ok(value);
    }
    let code = value.get("code").and_then(Value::as_str).unwrap_or("http_error").to_string();
    let message = value
        .get("error")
        .and_then(Value::as_str)
        .map(str::to_string)
        .unwrap_or_else(|| format!("Server returned HTTP {status}"));
    let exit = match status {
        400 | 404 | 405 | 409 | 413 | 415 | 422 => EXIT_USAGE,
        401 | 403 => EXIT_DELIVERY,
        _ => EXIT_DELIVERY,
    };
    Err(CliError::with_code(exit, format!("{code}: {message}")))
}

fn post_open_api(state: &InstanceState, path: &str, body: &Value) -> CliResult<Value> {
    let payload = serde_json::to_vec(body).unwrap_or_else(|_| b"{}".to_vec());
    let url = format!("{}{}", state.base_url(), path);
    let (status, _, response_body) = request(
        "POST",
        &url,
        &[
            ("Content-Type", "application/json; charset=utf-8"),
            ("Accept", "application/json"),
        ],
        &payload,
        Duration::from_secs(5),
    )
    .map_err(|error| CliError::with_code(EXIT_DELIVERY, error.message))?;
    let value: Value = serde_json::from_slice(&response_body).unwrap_or_else(|_| json!({}));
    if status == 200 && value.get("ok").and_then(Value::as_bool) == Some(true) {
        return Ok(value);
    }
    let code = value.get("code").and_then(Value::as_str).unwrap_or("http_error").to_string();
    let message = value
        .get("error")
        .and_then(Value::as_str)
        .map(str::to_string)
        .unwrap_or_else(|| format!("Server returned HTTP {status}"));
    let exit = match status {
        410 => EXIT_NOT_RUNNING,
        400 | 403 | 404 | 405 | 409 | 413 | 415 | 422 => EXIT_USAGE,
        _ => EXIT_DELIVERY,
    };
    Err(CliError::with_code(exit, format!("{code}: {message}")))
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if crate::ole_session::wants_session(args) {
        return crate::ole_session::run(args);
    }
    if wants_help(args) {
        print!("{OPEN_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("open", args);
    let mode = reader.value(&["--mode"])?;
    let window_flag = reader.flag(&["--window"])?;
    let mode = if window_flag {
        if let Some(value) = &mode {
            if !value.eq_ignore_ascii_case("window") {
                return Err(CliError::usage("open: --window and --mode panel disagree"));
            }
        }
        Some("window".to_string())
    } else {
        mode
    };
    let origin = reader.value(&["--origin"])?.unwrap_or_default();
    let no_start = reader.flag(&["--no-start"])?;
    let port = match reader.value(&["--port"])? {
        Some(value) => value
            .parse::<u16>()
            .map_err(|_| CliError::usage(format!("open: --port must be a number, got {value:?}")))?,
        None => 0,
    };
    let state_dir = reader.value(&["--state-dir"])?;
    let timeout = reader
        .value(&["--timeout"])?
        .map(|value| value.parse::<f64>().unwrap_or(20.0))
        .unwrap_or(20.0);
    let print_url = reader.flag(&["--print-url"])?;
    let no_browser = reader.flag(&["--no-browser"])? || browser_suppressed();
    let as_json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let target = positionals
        .first()
        .ok_or_else(|| CliError::with_code(EXIT_USAGE, "open: provide a file or formularly:// address"))?;
    if positionals.len() > 1 {
        return Err(CliError::with_code(EXIT_USAGE, format!("open: unexpected argument: {}", positionals[1])));
    }
    let open = build_request(target, mode.as_deref(), &origin, state_dir.as_deref())?;
    let mut state = discover_instance(state_dir.as_deref());
    let mut started_server_here = false;
    if state.is_none() {
        if no_start {
            return Err(CliError::with_code(
                EXIT_NOT_RUNNING,
                "Formularly is not running. Start Formularly first, or omit --no-start.",
            ));
        }
        state = Some(start_detached_server(port, state_dir.as_deref(), timeout, None)?);
        started_server_here = true;
    }
    let state = state.unwrap();
    let mut action = "open_url".to_string();
    let mut window_url = String::new();
    let mut request_id = String::new();
    let mut effective_mode = open.mode.clone();
    if let Some(token) = &open.direct_token {
        let resolved = post_open_api(&state, "/api/open/resolve", &json!({ "token": token }))?;
        if resolved.get("consumed").and_then(Value::as_bool) == Some(true) {
            return Err(CliError::with_code(
                EXIT_NOT_RUNNING,
                "already_consumed: This Formularly link was already used",
            ));
        }
        window_url = format!("{}/#open={}", state.base_url(), token);
        request_id = resolved
            .get("requestId")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        if let Some(mode) = resolved.get("mode").and_then(Value::as_str) {
            effective_mode = mode.to_string();
        }
    } else if let Some(equation_id) = &open.equation_id {
        let mut body = json!({
            "equationId": equation_id,
            "mode": open.mode,
            "host": "app",
            "source": "cli",
            "action": "open",
        });
        if let Some(document) = &open.document {
            body["document"] = json!(document);
        }
        if let Some(rev) = open.rev {
            body["rev"] = json!(rev);
        }
        let response = post_open_api(&state, "/api/open/request", &body)?;
        window_url = response
            .get("webUrl")
            .and_then(Value::as_str)
            .map(str::to_string)
            .unwrap_or_else(|| {
                format!(
                    "{}/#open={}",
                    state.base_url(),
                    response.get("token").and_then(Value::as_str).unwrap_or("")
                )
            });
        request_id = response
            .get("requestId")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        if let Some(mode) = response.get("mode").and_then(Value::as_str) {
            effective_mode = mode.to_string();
        }
    } else {
        let response = match post_open(&state, &open) {
            Ok(response) => response,
            Err(error) if error.code == EXIT_DELIVERY => {
                // The recorded instance may have restarted with a new token.
                match discover_instance(state_dir.as_deref()) {
                    Some(fresh) if fresh.instance_id != state.instance_id => post_open(&fresh, &open)?,
                    _ => return Err(error),
                }
            }
            Err(error) => return Err(error),
        };
        action = response
            .get("action")
            .and_then(Value::as_str)
            .unwrap_or("open_url")
            .to_string();
        window_url = response
            .get("window_url")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        request_id = response
            .get("request_id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
    }
    let mut opened = false;
    if action == "open_url" && !window_url.is_empty() && !print_url && !no_browser {
        let window_action = if effective_mode == "window" {
            formularly_window_ipc::WindowAction::OpenNew
        } else {
            formularly_window_ipc::WindowAction::Open
        };
        match open_native_window(&window_url, state_dir.as_deref(), window_action, started_server_here) {
            Ok(_) => opened = true,
            Err(message) => {
                return Err(CliError::with_code(
                    EXIT_START,
                    format!("Could not open the Formularly window: {message}"),
                ));
            }
        }
    }
    if as_json {
        let result = json!({
            "ok": true,
            "action": action,
            "request_id": request_id,
            "mode": effective_mode,
            "url": window_url,
            "instance": { "pid": state.pid, "port": state.port },
            "opened_browser": opened,
        });
        println!("{}", serde_json::to_string(&result).unwrap_or_else(|_| "{}".to_string()));
    } else if action == "delivered" {
        println!("Formularly: focused the running window");
    } else if print_url || !opened {
        println!("{window_url}");
    } else {
        println!("Formularly: opened {window_url}");
    }
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_document_paths() {
        let dir = std::env::temp_dir().join(format!("formularly-open-test-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let file = dir.join("eq.tex");
        std::fs::write(&file, "x^2").unwrap();
        assert!(validate_document_path(file.to_str().unwrap(), None).is_ok());
        let bad = dir.join("eq.exe");
        std::fs::write(&bad, "x").unwrap();
        assert_eq!(validate_document_path(bad.to_str().unwrap(), None).unwrap_err().code, 2);
        assert_eq!(validate_document_path("/definitely/missing.tex", None).unwrap_err().code, 2);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn parses_formularly_urls() {
        let dir = std::env::temp_dir().join(format!("formularly-open-url-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let file = dir.join("doc.eqe");
        std::fs::write(&file, "{}").unwrap();
        let url = format!("formularly://edit?file={}&mode=window&title=Sample&origin=word", file.to_string_lossy());
        let request = parse_formularly_url(&url, None, None).unwrap();
        assert_eq!(request.mode, "window");
        assert_eq!(request.title, "Sample");
        assert_eq!(request.origin, "word");
        assert!(parse_formularly_url("formularly://edit", None, None).is_err());
        assert!(parse_formularly_url("formularly://bogus?file=x", None, None).is_err());
        assert!(parse_formularly_url("formularly://edit?file=x&unknown=1", None, None).is_err());
        let data = parse_formularly_url("formularly://edit?data=x%5E2%2B1&name=link.tex", None, Some(dir.to_str().unwrap())).unwrap();
        assert!(std::path::Path::new(&data.path).is_file());
        let latex = parse_formularly_url("formularly://edit?latex=x%5E2%20%2B%201", None, Some(dir.to_str().unwrap())).unwrap();
        assert!(std::path::Path::new(&latex.path).is_file());
        assert_eq!(std::fs::read_to_string(&latex.path).unwrap(), "x^2 + 1");

        let token = "fq1.eyJhIjoxfQ.c2lnbmF0dXJl";
        let link = parse_formularly_url(&format!("formularly://open?token={token}&mode=window"), None, None).unwrap();
        assert_eq!(link.direct_token.as_deref(), Some(token));
        assert_eq!(link.mode, "window");
        assert!(link.equation_id.is_none());
        assert!(parse_formularly_url("formularly://open?token=bad", None, None).is_err());

        let marker = parse_formularly_url(
            "formularly://equation/eq_ABC123DEF456?doc=paper.docx&rev=2&mode=panel",
            None,
            None,
        )
        .unwrap();
        assert_eq!(marker.equation_id.as_deref(), Some("eq_ABC123DEF456"));
        assert_eq!(marker.document.as_deref(), Some("paper.docx"));
        assert_eq!(marker.rev, Some(2));
        let open_id = parse_formularly_url("formularly://open?id=eq_ABC123DEF456&mode=panel", None, None).unwrap();
        assert_eq!(open_id.equation_id.as_deref(), Some("eq_ABC123DEF456"));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
