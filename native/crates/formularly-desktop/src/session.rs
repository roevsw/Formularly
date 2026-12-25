//! Desktop launch flow: parse the command line, reuse a running window or
//! service, start the local service, hand open requests to the editor and
//! wait until stopped.

use crate::args::{self, DesktopArgs};
use crate::http::{self, BaseUrl};
use crate::instance::{self, ForwardOutcome, InstanceRecord, IpcRequest, IpcResponse};
use crate::links::{self, OpenTarget};
use crate::server::{self, Health, LaunchRequest, ServerLauncher, StartOutcome};
use crate::settings::{self, Env, OpenMode, Platform, Settings, SettingsStore};
use crate::window::{OpenOutcome, WindowOpener};
use formularly_core::focus;
use serde_json::{json, Value};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;

const MAX_EQUATION_FILE_BYTES: u64 = 16 * 1024 * 1024;
const IPC_TIMEOUT: Duration = Duration::from_secs(3);

/// Everything the launch flow needs from its surroundings. Tests inject a
/// launcher and an opener; the binary uses the system ones.
pub struct Context {
    pub env: Env,
    pub platform: Platform,
    pub launcher: Arc<dyn ServerLauncher>,
    pub opener: Arc<dyn WindowOpener>,
    pub current_exe: Option<PathBuf>,
}

impl Context {
    pub fn system() -> Context {
        let env = settings::process_env();
        let platform = Platform::current();
        Context {
            env: env.clone(),
            platform,
            launcher: Arc::new(server::CommandLauncher),
            opener: Arc::new(crate::window::SystemOpener::new(platform, env)),
            current_exe: std::env::current_exe().ok(),
        }
    }

    pub fn new(
        env: Env,
        platform: Platform,
        launcher: Arc<dyn ServerLauncher>,
        opener: Arc<dyn WindowOpener>,
    ) -> Context {
        Context { env, platform, launcher, opener, current_exe: None }
    }
}

fn report_outcome(outcome: &crate::window::OpenOutcome, url: &str, out: &mut dyn Write, err: &mut dyn Write) {
    match outcome {
        crate::window::OpenOutcome::Error { message } => {
            let _ = writeln!(err, "error: {message}");
        }
        _ => {
            let _ = writeln!(out, "{}", outcome.message(url));
        }
    }
}

/// True while the native window host recorded in `runtime_dir` accepts
/// connections. The host removes its record when the last window closes.
fn window_host_alive(runtime_dir: &Path) -> bool {
    let record_path = formularly_window_ipc::record_path(runtime_dir);
    match formularly_window_ipc::read_record(&record_path) {
        Ok(Some(record)) => {
            std::net::TcpStream::connect_timeout(&record.address(), Duration::from_millis(250)).is_ok()
        }
        _ => false,
    }
}

/// Ask the native window host to close every window and stop.
fn stop_window_host(runtime_dir: &Path) {
    let stopped = formularly_window_ipc::send_control(
        runtime_dir,
        &formularly_window_ipc::ControlRequest::action(formularly_window_ipc::WindowAction::Exit),
        Duration::from_secs(2),
    );
    let _ = stopped;
}

fn outcome_message(code: Option<&str>, url: Option<&str>) -> String {
    let url = url.unwrap_or("");
    match code {
        Some("app") => "Opened in an app window.".to_string(),
        Some("browser") => "Opened in your default browser.".to_string(),
        Some("failed") => format!("Could not open the Formularly window. Open this address: {url}"),
        _ => "Opened in the running Formularly window.".to_string(),
    }
}

fn new_equation_id() -> Result<String, String> {
    const ALPHABET: &[u8; 32] = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";
    let mut bytes = [0u8; 12];
    getrandom::getrandom(&mut bytes).map_err(|e| format!("Could not generate an equation id: {e}"))?;
    let mut id = String::from("eq_");
    for byte in bytes {
        id.push(ALPHABET[(byte & 31) as usize] as char);
    }
    Ok(id)
}

fn post_open_request(base_url: &str, body: &Value, timeout: Duration) -> Result<String, String> {
    let base = BaseUrl::parse(base_url).map_err(|e| e.message)?;
    let (status, value) = http::post_json(&base, "/api/open/request", body, timeout)
        .map_err(|e| format!("Could not create an open token: {}", e.message))?;
    if status != 200 || value.get("ok").and_then(|v| v.as_bool()) != Some(true) {
        let message = value
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("Could not create an open token");
        return Err(message.to_string());
    }
    let token = value
        .get("token")
        .and_then(|v| v.as_str())
        .ok_or_else(|| "The service did not return an open token.".to_string())?;
    links::check_token_syntax(token).map_err(|e| e.message)
}

fn read_equation_payload(path: &Path) -> Result<Value, String> {
    let metadata = std::fs::metadata(path).map_err(|e| format!("Could not read {}: {e}", path.display()))?;
    if metadata.len() > MAX_EQUATION_FILE_BYTES {
        return Err(format!("{} is too large to open as an equation file.", path.display()));
    }
    let text = std::fs::read_to_string(path).map_err(|e| format!("Could not read {}: {e}", path.display()))?;
    let data: Value = serde_json::from_str(&text)
        .map_err(|e| format!("{} is not a valid equation file: {e}", path.display()))?;
    let ast = data
        .get("ast")
        .filter(|v| v.is_object())
        .cloned()
        .or_else(|| {
            if data.get("type").and_then(|v| v.as_str()) == Some("math") {
                Some(data.clone())
            } else {
                None
            }
        });
    let Some(ast) = ast else {
        return Err("The file does not contain a Formularly equation.".to_string());
    };
    let title = data
        .get("title")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .or_else(|| path.file_stem().and_then(|s| s.to_str()).map(|s| s.to_string()));
    let latex = data.get("latex").cloned().filter(|v| !v.is_null());
    Ok(json!({
        "equationId": new_equation_id()?,
        "host": "app",
        "source": "desktop",
        "payload": {
            "ast": ast,
            "latex": latex,
            "title": title,
        }
    }))
}

/// Turn an open target into the URL the editor window should load.
pub fn resolve_open_url(
    base_url: &str,
    target: &OpenTarget,
    default_mode: OpenMode,
    timeout: Duration,
) -> Result<String, String> {
    match target {
        OpenTarget::Token(token) => links::build_web_url(token, base_url).map_err(|e| e.message),
        OpenTarget::Equation { equation_id, document, rev, mode } => {
            let mut body = serde_json::Map::new();
            body.insert("equationId".into(), json!(equation_id));
            body.insert("host".into(), json!("app"));
            body.insert("source".into(), json!("desktop"));
            if let Some(document) = document {
                body.insert("document".into(), json!(document));
            }
            if let Some(rev) = rev {
                body.insert("rev".into(), json!(rev));
            }
            let mode_value = mode.clone().unwrap_or_else(|| default_mode.as_str().to_string());
            body.insert("mode".into(), json!(mode_value));
            let token = post_open_request(base_url, &Value::Object(body), timeout)?;
            links::build_web_url(&token, base_url).map_err(|e| e.message)
        }
        OpenTarget::File(path) => {
            let body = read_equation_payload(path)?;
            let token = post_open_request(base_url, &body, timeout)?;
            links::build_web_url(&token, base_url).map_err(|e| e.message)
        }
    }
}

enum ForwardResult {
    Forwarded,
    NotRunning,
    Failed(i32),
}

fn forward_open_arguments(
    instance_file: &Path,
    raw_args: &[String],
    browser: Option<bool>,
    timeout: Duration,
    out: &mut dyn Write,
    err: &mut dyn Write,
) -> ForwardResult {
    for raw in raw_args {
        match instance::send_open(instance_file, raw, browser, timeout) {
            Ok(ForwardOutcome::NotRunning) => return ForwardResult::NotRunning,
            Ok(ForwardOutcome::Forwarded(response)) if response.ok => {
                let _ = writeln!(
                    out,
                    "{}",
                    outcome_message(response.opened.as_deref(), response.url.as_deref())
                );
            }
            Ok(ForwardOutcome::Forwarded(response)) => {
                let message = response
                    .error
                    .unwrap_or_else(|| "The running window could not open the equation.".to_string());
                let _ = writeln!(err, "error: {message}");
                return ForwardResult::Failed(1);
            }
            Err(error) => {
                let _ = writeln!(err, "error: {error}");
                return ForwardResult::Failed(1);
            }
        }
    }
    ForwardResult::Forwarded
}

fn forward_focus(
    instance_file: &Path,
    tool: &str,
    window_id: Option<&str>,
    browser: Option<bool>,
    timeout: Duration,
    out: &mut dyn Write,
    err: &mut dyn Write,
) -> ForwardResult {
    match instance::send_focus(instance_file, tool, window_id, browser, timeout) {
        Ok(ForwardOutcome::NotRunning) => ForwardResult::NotRunning,
        Ok(ForwardOutcome::Forwarded(response)) if response.ok => {
            let url = response.url.clone().unwrap_or_default();
            let _ = writeln!(out, "{}", outcome_message(response.opened.as_deref(), Some(&url)));
            ForwardResult::Forwarded
        }
        Ok(ForwardOutcome::Forwarded(response)) => {
            let message = response
                .error
                .unwrap_or_else(|| "The running window could not open the focus window.".to_string());
            let _ = writeln!(err, "error: {message}");
            ForwardResult::Failed(1)
        }
        Err(error) => {
            let _ = writeln!(err, "error: {error}");
            ForwardResult::Failed(1)
        }
    }
}

/// Hand a focus request and any open arguments to the running shell.
fn forward_running_requests(
    instance_file: &Path,
    args: &DesktopArgs,
    timeout: Duration,
    out: &mut dyn Write,
    err: &mut dyn Write,
) -> ForwardResult {
    if let Some(tool) = args.focus.as_deref() {
        match forward_focus(instance_file, tool, args.focus_window.as_deref(), Some(args.browser), timeout, out, err) {
            ForwardResult::Forwarded => {}
            other => return other,
        }
    }
    if args.open_args.is_empty() {
        return ForwardResult::Forwarded;
    }
    forward_open_arguments(instance_file, &args.open_args, Some(args.browser), timeout, out, err)
}

struct LegacyInstance {
    url: String,
    port: Option<u16>,
}

fn read_legacy_instance(env: &Env, platform: Platform) -> Option<LegacyInstance> {
    let path = settings::user_data_dir(env, platform).join("instance.json");
    let text = std::fs::read_to_string(path).ok()?;
    let value: Value = serde_json::from_str(&text).ok()?;
    let url = value.get("url").and_then(|v| v.as_str())?.to_string();
    if !url.starts_with("http://") && !url.starts_with("https://") {
        return None;
    }
    let port = value.get("port").and_then(|v| v.as_u64()).and_then(|p| u16::try_from(p).ok());
    Some(LegacyInstance { url, port })
}

fn find_running(
    ctx: &Context,
    instance_file: &Path,
    host: &str,
    port_arg: Option<u16>,
    https: bool,
    probe_timeout: Duration,
) -> Option<(String, Health)> {
    let scheme = if https { "https" } else { "http" };
    let record = instance::read_record(instance_file).ok().flatten();
    let legacy = read_legacy_instance(&ctx.env, ctx.platform);
    let mut candidates: Vec<String> = Vec::new();
    match port_arg {
        Some(0) => return None,
        Some(port) => {
            if let Some(record) = &record {
                if record.port == port {
                    candidates.push(record.url.clone());
                }
            }
            if let Some(legacy) = &legacy {
                if legacy.port == Some(port) {
                    candidates.push(legacy.url.clone());
                }
            }
            candidates.push(server::build_url(scheme, host, port));
        }
        None => {
            if let Some(record) = &record {
                if !https || record.url.starts_with("https://") {
                    candidates.push(record.url.clone());
                }
            }
            if let Some(legacy) = &legacy {
                if !https || legacy.url.starts_with("https://") {
                    candidates.push(legacy.url.clone());
                }
            }
            candidates.push(server::build_url(scheme, host, server::default_port(https)));
        }
    }
    let mut seen: Vec<String> = Vec::new();
    for url in candidates {
        if seen.contains(&url) {
            continue;
        }
        seen.push(url.clone());
        if let Some(health) = server::probe_health(&url, probe_timeout) {
            return Some((url, health));
        }
    }
    None
}

fn open_with_base(
    ctx: &Context,
    args: &DesktopArgs,
    settings: &Settings,
    base_url: &str,
    targets: &[(String, OpenTarget)],
    probe_timeout: Duration,
    out: &mut dyn Write,
    err: &mut dyn Write,
) -> i32 {
    for (_, target) in targets {
        match resolve_open_url(base_url, target, settings.open_mode, probe_timeout) {
            Ok(open_url) => {
                if !args.no_browser {
                    let outcome = ctx.opener.open_target(&open_url, args.browser, settings.open_mode == OpenMode::Window);
                    report_outcome(&outcome, &open_url, out, err);
                    if matches!(outcome, OpenOutcome::Error { .. }) {
                        return 1;
                    }
                }
            }
            Err(message) => {
                let _ = writeln!(err, "error: {message}");
                return 1;
            }
        }
    }
    if targets.is_empty() && !args.no_browser {
        let outcome = ctx.opener.open_target(base_url, args.browser, false);
        report_outcome(&outcome, base_url, out, err);
        if matches!(outcome, OpenOutcome::Error { .. }) {
            return 1;
        }
    }
    if let Some(tool) = args.focus.as_deref() {
        match focus::focus_url(base_url, tool, args.focus_window.as_deref()) {
            Ok(focus_url) => {
                if !args.no_browser {
                    let outcome = ctx.opener.open_focus(&focus_url, tool, args.browser);
                    report_outcome(&outcome, &focus_url, out, err);
                    if matches!(outcome, OpenOutcome::Error { .. }) {
                        return 1;
                    }
                }
            }
            Err(message) => {
                let _ = writeln!(err, "error: {message}");
                return 1;
            }
        }
    }
    0
}

#[allow(clippy::too_many_arguments)]
fn run_check(
    ctx: &Context,
    args: &DesktopArgs,
    settings: &Settings,
    host: &str,
    preferred_port: u16,
    explicit_port: bool,
    https: bool,
    config_dir: &Path,
    runtime_dir: &Path,
    instance_file: &Path,
    probe_timeout: Duration,
    out: &mut dyn Write,
    err: &mut dyn Write,
) -> i32 {
    let _ = err;
    let _ = writeln!(out, "Formularly {}", formularly_core::PRODUCT_VERSION);
    let _ = writeln!(out, "  Config folder:  {}", config_dir.display());
    let _ = writeln!(out, "  Runtime folder: {}", runtime_dir.display());
    let _ = writeln!(out, "  Open mode:      {}", settings.open_mode);
    if https {
        let _ = writeln!(out, "  HTTPS:          enabled");
    }
    let running = if args.new_instance {
        None
    } else {
        find_running(ctx, instance_file, host, args.port, https, probe_timeout)
    };
    if let Some((url, health)) = &running {
        let version = health
            .version
            .clone()
            .unwrap_or_else(|| formularly_core::PRODUCT_VERSION.to_string());
        let pid = instance::read_record(instance_file).ok().flatten().map(|r| r.pid);
        match pid {
            Some(pid) => {
                let _ = writeln!(out, "  Instance:       running at {url} (pid {pid}, Formularly {version})");
            }
            None => {
                let _ = writeln!(out, "  Instance:       running at {url} (Formularly {version})");
            }
        }
    } else {
        let _ = writeln!(out, "  Instance:       not running");
    }
    if let Some((url, _)) = &running {
        let _ = writeln!(out, "  Port {preferred_port}:    Formularly is already running at {url}");
        let _ = writeln!(out, "Ready: opens the running instance.");
        return 0;
    }
    if args.port == Some(0) {
        let _ = writeln!(out, "  Port:           any free port (--port 0)");
        let _ = writeln!(out, "Ready.");
        return 0;
    }
    if server::port_is_free(host, preferred_port, server::PORT_CONNECT_TIMEOUT) {
        let _ = writeln!(out, "  Port {preferred_port}:    free");
        let _ = writeln!(out, "Ready.");
        0
    } else if explicit_port {
        let _ = writeln!(out, "  Port {preferred_port}:    in use by another program");
        let _ = writeln!(out, "Cannot start: choose a different port with --port.");
        1
    } else {
        let _ = writeln!(out, "  Port {preferred_port}:    in use by another program; a free port will be chosen");
        let _ = writeln!(out, "Ready.");
        0
    }
}

/// Run the desktop shell. Returns the process exit code (0 success, 1 error,
/// 2 usage error).
pub fn run(argv: &[String], ctx: &Context, out: &mut dyn Write, err: &mut dyn Write) -> i32 {
    let args = match args::parse(argv) {
        Ok(args) => args,
        Err(error) => {
            let _ = writeln!(err, "error: {error}");
            let _ = write!(err, "{}", args::usage());
            return 2;
        }
    };
    if args.help {
        let _ = write!(out, "{}", args::help_text());
        return 0;
    }
    if args.version {
        let _ = writeln!(out, "Formularly {}", formularly_core::PRODUCT_VERSION);
        return 0;
    }

    let config_dir = settings::config_dir(&ctx.env, ctx.platform);
    let runtime_dir = settings::runtime_dir(&ctx.env, ctx.platform);
    let store = SettingsStore::new(config_dir.join(settings::SETTINGS_FILE));
    let mut settings = match store.load() {
        Ok(settings) => settings,
        Err(error) => {
            let _ = writeln!(err, "error: {error}");
            return 1;
        }
    };
    if let Some(mode) = args.mode.as_deref() {
        if let Some(parsed) = OpenMode::parse(mode) {
            settings.open_mode = parsed;
        }
    }
    let host = args.host.clone().unwrap_or_else(|| settings.host.clone());
    let https = args.https;
    let preferred_port = args.port.unwrap_or_else(|| server::default_port(https));
    let explicit_port = matches!(args.port, Some(port) if port != 0);
    let probe_timeout = server::env_duration(&ctx.env, "FORMULARLY_PROBE_TIMEOUT", server::DEFAULT_PROBE_TIMEOUT);
    let startup_timeout = server::env_duration(&ctx.env, "FORMULARLY_STARTUP_TIMEOUT", server::DEFAULT_STARTUP_TIMEOUT);
    let instance_file = runtime_dir.join(settings::INSTANCE_FILE);
    let lock_file = runtime_dir.join(settings::INSTANCE_LOCK_FILE);

    let mut targets: Vec<(String, OpenTarget)> = Vec::new();
    for raw in &args.open_args {
        match links::classify_open_argument(raw, |path| path.exists()) {
            Ok(target) => targets.push((raw.clone(), target)),
            Err(error) => {
                let _ = writeln!(err, "error: {error}");
                return 1;
            }
        }
    }

    if args.check {
        return run_check(
            ctx,
            &args,
            &settings,
            &host,
            preferred_port,
            explicit_port,
            https,
            &config_dir,
            &runtime_dir,
            &instance_file,
            probe_timeout,
            out,
            err,
        );
    }

    if !args.new_instance && !args.dry_run && settings.reuse_instance && (!targets.is_empty() || args.focus.is_some()) {
        match forward_running_requests(&instance_file, &args, IPC_TIMEOUT, out, err) {
            ForwardResult::Forwarded => return 0,
            ForwardResult::Failed(code) => return code,
            ForwardResult::NotRunning => {
                instance::cleanup_stale(&instance_file, &lock_file);
            }
        }
    }

    if !args.new_instance && !args.dry_run {
        if let Some((url, health)) = find_running(ctx, &instance_file, &host, args.port, https, probe_timeout) {
            let version = health
                .version
                .clone()
                .unwrap_or_else(|| formularly_core::PRODUCT_VERSION.to_string());
            let _ = writeln!(out, "Formularly {version} is already running at {url}");
            return open_with_base(ctx, &args, &settings, &url, &targets, probe_timeout, out, err);
        }
    }

    let program = server::resolve_server_program(&ctx.env, ctx.current_exe.as_deref(), args.server_bin.as_deref());
    let request = LaunchRequest {
        program: program.clone(),
        host: host.clone(),
        preferred_port,
        explicit_port,
        https,
        mcp_port: args.mcp_port,
        verbose: args.verbose,
        allow_reuse: !args.new_instance,
        desktop_channel: if args.new_instance { None } else { Some(instance_file.clone()) },
    };

    if args.dry_run {
        let scheme = if https { "https" } else { "http" };
        let port = if preferred_port == 0 {
            server::find_free_port(&host).unwrap_or(0)
        } else {
            preferred_port
        };
        let url = server::build_url(scheme, &host, port);
        let args_line = server::build_server_args(&host, port, https, args.mcp_port, args.verbose).join(" ");
        let _ = writeln!(out, "Would start: {} {args_line}", program.display());
        let _ = writeln!(out, "Would listen on: {url}");
        for (_, target) in &targets {
            match target {
                OpenTarget::Token(token) => {
                    let open_url = links::build_web_url(token, &url).unwrap_or_else(|_| url.clone());
                    let _ = writeln!(out, "Would open: {open_url}");
                }
                OpenTarget::Equation { equation_id, .. } => {
                    let _ = writeln!(out, "Would open: equation {equation_id} at {url}");
                }
                OpenTarget::File(path) => {
                    let _ = writeln!(out, "Would open: {} at {url}", path.display());
                }
            }
        }
        if let Some(tool) = args.focus.as_deref() {
            match focus::focus_url(&url, tool, args.focus_window.as_deref()) {
                Ok(focus_url) => {
                    let _ = writeln!(out, "Would open focus: {focus_url}");
                }
                Err(message) => {
                    let _ = writeln!(err, "error: {message}");
                    return 1;
                }
            }
        }
        if targets.is_empty() && !args.no_browser {
            let _ = writeln!(out, "Would open: {url}");
        }
        return 0;
    }

    let mut _lock: Option<instance::InstanceLock> = None;
    if !args.new_instance {
        match instance::InstanceLock::acquire_with_timeout(&lock_file, Duration::from_secs(2), Duration::from_millis(25)) {
            Ok(Some(lock)) => {
                _lock = Some(lock);
                instance::remove_record(&instance_file);
            }
            Ok(None) => {
                if settings.reuse_instance && (!targets.is_empty() || args.focus.is_some()) {
                    match forward_running_requests(&instance_file, &args, IPC_TIMEOUT, out, err) {
                        ForwardResult::Forwarded => return 0,
                        ForwardResult::Failed(code) => return code,
                        ForwardResult::NotRunning => {}
                    }
                }
                let _ = writeln!(err, "error: Formularly is already starting. Try again in a moment.");
                return 1;
            }
            Err(error) => {
                let _ = writeln!(err, "error: {error}");
                return 1;
            }
        }
    }

    let outcome = match server::start_or_reuse(ctx.launcher.as_ref(), &request, probe_timeout, startup_timeout) {
        Ok(outcome) => outcome,
        Err(error) => {
            let _ = writeln!(err, "error: {error}");
            return 1;
        }
    };
    let (mut handle, url, _port, health) = match outcome {
        StartOutcome::AlreadyRunning { url, health } => {
            let version = health
                .version
                .clone()
                .unwrap_or_else(|| formularly_core::PRODUCT_VERSION.to_string());
            let _ = writeln!(out, "Formularly {version} is already running at {url}");
            return open_with_base(ctx, &args, &settings, &url, &targets, probe_timeout, out, err);
        }
        StartOutcome::Started { handle, url, port, note, health } => {
            if let Some(note) = note {
                let _ = writeln!(out, "{note}");
            }
            (handle, url, port, health)
        }
    };

    let native_window = Arc::new(AtomicBool::new(false));
    let mut ipc_server: Option<instance::IpcServer> = None;
    if !args.new_instance {
        let secret = match instance::new_secret() {
            Ok(secret) => secret,
            Err(error) => {
                let _ = writeln!(err, "error: {error}");
                let _ = handle.stop();
                return 1;
            }
        };
        let base = url.clone();
        let opener = ctx.opener.clone();
        let prefer_browser_default = args.browser;
        let settings_path = store.path.clone();
        let mode_default = settings.open_mode;
        let native_window_ipc = native_window.clone();
        let handler = move |request: IpcRequest| -> IpcResponse {
            match request.action.as_str() {
                "open" => {
                    let Some(arg) = request.arg.as_deref() else {
                        return IpcResponse::error("Open request has no argument");
                    };
                    let target = match links::classify_open_argument(arg, |path| path.exists()) {
                        Ok(target) => target,
                        Err(error) => return IpcResponse::error(error.message),
                    };
                    let mode = SettingsStore::new(settings_path.clone())
                        .load()
                        .map(|current| current.open_mode)
                        .unwrap_or(mode_default);
                    match resolve_open_url(&base, &target, mode, Duration::from_secs(2)) {
                        Ok(open_url) => {
                            let prefer_browser = request.browser.unwrap_or(prefer_browser_default);
                            let outcome = opener.open_target(&open_url, prefer_browser, mode == OpenMode::Window);
                            if matches!(outcome, OpenOutcome::App { .. }) {
                                native_window_ipc.store(true, Ordering::SeqCst);
                            }
                            let (ok, error) = match &outcome {
                                OpenOutcome::Error { message } => (false, Some(message.clone())),
                                _ => (true, None),
                            };
                            IpcResponse {
                                ok,
                                url: Some(open_url),
                                opened: Some(outcome.code().to_string()),
                                error,
                            }
                        }
                        Err(message) => IpcResponse::error(message),
                    }
                }
                "focus" => {
                    let Some(tool) = request.arg.as_deref() else {
                        return IpcResponse::error("Focus request has no tool");
                    };
                    match focus::focus_url(&base, tool, request.window.as_deref()) {
                        Ok(focus_url) => {
                            let prefer_browser = request.browser.unwrap_or(prefer_browser_default);
                            let outcome = opener.open_focus(&focus_url, tool, prefer_browser);
                            let (ok, error) = match &outcome {
                                OpenOutcome::Error { message } => (false, Some(message.clone())),
                                _ => (true, None),
                            };
                            IpcResponse {
                                ok,
                                url: Some(focus_url),
                                opened: Some(outcome.code().to_string()),
                                error,
                            }
                        }
                        Err(message) => IpcResponse::error(message),
                    }
                }
                "ping" => IpcResponse { ok: true, url: Some(base.clone()), opened: None, error: None },
                other => IpcResponse::error(format!("Unknown request '{other}'")),
            }
        };
        match instance::IpcServer::start(secret.clone(), handler) {
            Ok(listener) => {
                let record = InstanceRecord::new(
                    listener.port(),
                    url.clone(),
                    secret,
                    formularly_core::PRODUCT_VERSION.to_string(),
                );
                if let Err(error) = instance::write_record(&instance_file, &record) {
                    let _ = writeln!(err, "error: {error}");
                    let _ = handle.stop();
                    return 1;
                }
                ipc_server = Some(listener);
            }
            Err(error) => {
                let _ = writeln!(err, "error: {error}");
                let _ = handle.stop();
                return 1;
            }
        }
    }

    let mut window_host_seen = false;
    for (_, target) in &targets {
        match resolve_open_url(&url, target, settings.open_mode, probe_timeout) {
            Ok(open_url) => {
                if !args.no_browser {
                    let outcome = ctx.opener.open_target(&open_url, args.browser, settings.open_mode == OpenMode::Window);
                    if matches!(outcome, OpenOutcome::App { .. }) {
                        native_window.store(true, Ordering::SeqCst);
                        if window_host_alive(&runtime_dir) {
                            window_host_seen = true;
                        }
                    }
                    report_outcome(&outcome, &open_url, out, err);
                    if matches!(outcome, OpenOutcome::Error { .. }) {
                        if native_window.load(Ordering::SeqCst) {
                            stop_window_host(&runtime_dir);
                        }
                        let _ = handle.stop();
                        drop(ipc_server);
                        if !args.new_instance {
                            instance::remove_record(&instance_file);
                        }
                        return 1;
                    }
                }
            }
            Err(message) => {
                let _ = writeln!(err, "error: {message}");
                if native_window.load(Ordering::SeqCst) {
                    stop_window_host(&runtime_dir);
                }
                let _ = handle.stop();
                drop(ipc_server);
                if !args.new_instance {
                    instance::remove_record(&instance_file);
                }
                return 1;
            }
        }
    }
    if let Some(tool) = args.focus.as_deref() {
        match focus::focus_url(&url, tool, args.focus_window.as_deref()) {
            Ok(focus_url) => {
                if !args.no_browser {
                    let outcome = ctx.opener.open_focus(&focus_url, tool, args.browser);
                    report_outcome(&outcome, &focus_url, out, err);
                }
            }
            Err(message) => {
                let _ = writeln!(err, "error: {message}");
                let _ = handle.stop();
                drop(ipc_server);
                if !args.new_instance {
                    instance::remove_record(&instance_file);
                }
                return 1;
            }
        }
    }
    if targets.is_empty() && !args.no_browser {
        let outcome = ctx.opener.open_target(&url, args.browser, false);
        if matches!(outcome, OpenOutcome::App { .. }) {
            native_window.store(true, Ordering::SeqCst);
            if window_host_alive(&runtime_dir) {
                window_host_seen = true;
            }
        }
        report_outcome(&outcome, &url, out, err);
        if matches!(outcome, OpenOutcome::Error { .. }) {
            let _ = handle.stop();
            drop(ipc_server);
            if !args.new_instance {
                instance::remove_record(&instance_file);
            }
            return 1;
        }
    }

    let version = health
        .version
        .clone()
        .unwrap_or_else(|| formularly_core::PRODUCT_VERSION.to_string());
    let _ = writeln!(out, "Formularly {version} is running at {url}");
    let _ = writeln!(out, "Press Ctrl+C to stop.");
    let _ = out.flush();

    let mut stop_requested = false;
    let mut window_closed = false;
    loop {
        if crate::signals::stop_requested() {
            stop_requested = true;
            break;
        }
        if native_window.load(Ordering::SeqCst) {
            if window_host_alive(&runtime_dir) {
                window_host_seen = true;
            } else if window_host_seen {
                window_closed = true;
                break;
            }
        }
        if !handle.is_running() {
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    if native_window.load(Ordering::SeqCst) {
        stop_window_host(&runtime_dir);
    }
    let _ = handle.stop();
    drop(ipc_server);
    if !args.new_instance {
        instance::remove_record(&instance_file);
    }
    if stop_requested {
        let _ = writeln!(out, "Stopped.");
        0
    } else if window_closed {
        0
    } else {
        let _ = writeln!(err, "error: the local server stopped unexpectedly.");
        1
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::window::{OpenOutcome, RecordingOpener};

    #[test]
    fn equation_ids_have_the_expected_shape() {
        let id = new_equation_id().unwrap();
        assert!(id.starts_with("eq_"));
        assert_eq!(id.len(), 15);
        assert!(id[3..].bytes().all(|b| b"0123456789ABCDEFGHJKMNPQRSTVWXYZ".contains(&b)));
        assert_ne!(id, new_equation_id().unwrap());
        assert_eq!(links::validate_equation_id(&id).unwrap(), id);
    }

    #[test]
    fn equation_payload_is_read_from_sidecar_or_plain_ast_files() {
        let dir = std::env::temp_dir().join(format!("formularly-payload-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();

        let sidecar = dir.join("equation.eqe");
        std::fs::write(
            &sidecar,
            r#"{"ast":{"type":"math","children":[]},"latex":"x^2","title":"Square"}"#,
        )
        .unwrap();
        let payload = read_equation_payload(&sidecar).unwrap();
        assert_eq!(payload["payload"]["latex"], json!("x^2"));
        assert_eq!(payload["payload"]["title"], json!("Square"));
        assert_eq!(payload["host"], json!("app"));
        assert_eq!(payload["source"], json!("desktop"));
        assert!(payload["equationId"].as_str().unwrap().starts_with("eq_"));

        let plain = dir.join("plain.fqeq");
        std::fs::write(&plain, r#"{"type":"math","children":[]}"#).unwrap();
        let payload = read_equation_payload(&plain).unwrap();
        assert!(payload["payload"]["ast"]["type"] == json!("math"));
        assert_eq!(payload["payload"]["title"], json!("plain"));

        let wrong = dir.join("wrong.eqe");
        std::fs::write(&wrong, r#"{"hello":"world"}"#).unwrap();
        assert_eq!(
            read_equation_payload(&wrong).unwrap_err(),
            "The file does not contain a Formularly equation."
        );

        let broken = dir.join("broken.eqe");
        std::fs::write(&broken, "not json").unwrap();
        assert!(read_equation_payload(&broken).unwrap_err().contains("broken.eqe is not a valid equation file:"));

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn token_targets_build_web_urls_without_a_service() {
        let url = resolve_open_url(
            "http://127.0.0.1:8000/",
            &OpenTarget::Token("fq1.abc.def".into()),
            OpenMode::Panel,
            Duration::from_millis(200),
        )
        .unwrap();
        assert_eq!(url, "http://127.0.0.1:8000/#open=fq1.abc.def");
    }

    #[test]
    fn version_and_help_need_no_service() {
        let ctx = Context::new(
            Env::new(),
            Platform::Linux,
            Arc::new(server::CommandLauncher),
            Arc::new(RecordingOpener::new(OpenOutcome::Failed)),
        );
        let mut out = Vec::new();
        let mut err = Vec::new();
        let code = run(&["--version".to_string()], &ctx, &mut out, &mut err);
        assert_eq!(code, 0);
        assert_eq!(String::from_utf8(out).unwrap().trim(), format!("Formularly {}", formularly_core::PRODUCT_VERSION));

        let mut out = Vec::new();
        let mut err = Vec::new();
        let code = run(&["--help".to_string()], &ctx, &mut out, &mut err);
        assert_eq!(code, 0);
        assert!(String::from_utf8(out).unwrap().contains("--open-file"));
        assert!(err.is_empty());
    }

    #[test]
    fn usage_errors_return_code_two() {
        let ctx = Context::new(
            Env::new(),
            Platform::Linux,
            Arc::new(server::CommandLauncher),
            Arc::new(RecordingOpener::new(OpenOutcome::Failed)),
        );
        let mut out = Vec::new();
        let mut err = Vec::new();
        let code = run(&["--bogus".to_string()], &ctx, &mut out, &mut err);
        assert_eq!(code, 2);
        let text = String::from_utf8(err).unwrap();
        assert!(text.contains("unrecognized option '--bogus'"));
        assert!(text.contains("Usage: formularly-desktop"));
    }
}
