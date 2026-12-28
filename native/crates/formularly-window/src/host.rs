//! The native window host: one process that owns every Formularly window for
//! the user's session.
//!
//! It creates tao windows with the operating system webview (WebView2 on
//! Windows, WKWebView on macOS, WebKitGTK on Linux), injects the JavaScript
//! bridge, answers native file dialogs, print requests and new-window
//! requests, and listens on a loopback control port for other Formularly
//! programs that want to focus a window, load a page or open another window.

use crate::bridge::{
    canceled_response, decode_file_data, error_response, external_browser_command, external_http_url, file_entry_json,
    is_external_http_url, parse_bridge_message, parse_filters, resolve_script, resolve_window_url, sanitize_file_name,
    bridge_script, BridgeRequest, MAX_OPEN_FILE_BYTES,
};
#[cfg(target_os = "macos")]
use crate::menu_macos::{self, MenuCommand};
use formularly_core::PRODUCT_VERSION;
use formularly_window_ipc::{
    error_path, lock_path, new_secret, platform_name, record_path, remove_record, shutdown_local_server,
    write_record, ControlRequest, ControlResponse, HostInvocation, WindowAction, WindowHostRecord, DEFAULT_HEIGHT,
    DEFAULT_MIN_HEIGHT, DEFAULT_MIN_WIDTH, DEFAULT_TITLE, DEFAULT_WIDTH, MAX_CONTROL_BYTES,
    STARTUP_FAILURE_EXIT_CODE,
};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::sync::Arc;
use std::thread::JoinHandle;
use std::time::Duration;
use tao::dpi::LogicalSize;
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder, EventLoopProxy, EventLoopWindowTarget};
use tao::window::{Icon, Window, WindowBuilder, WindowId};
use url::Url;
use wry::{NewWindowResponse, WebView, WebViewBuilder};

const ICON_PNG: &[u8] = include_bytes!("../../../../app/assets/icons/icon-256.png");

enum HostEvent {
    Control { request: ControlRequest, reply: mpsc::SyncSender<ControlResponse> },
    Bridge { window_id: WindowId, message: String },
    NewWindow { opener_id: WindowId, url: String, width: Option<u32>, height: Option<u32> },
    TitleChanged { window_id: WindowId, title: String },
    ExitReady,
    #[cfg(target_os = "macos")]
    Menu(MenuCommand),
    #[cfg(target_os = "macos")]
    MenuNotTaken { window_id: WindowId, command: MenuCommand },
    #[cfg(target_os = "macos")]
    CloseWindow { window_id: WindowId },
}

struct WindowEntry {
    window: Window,
    webview: WebView,
    label: u64,
    base_url: String,
}

struct WindowSpec {
    url: String,
    base_url: String,
    title: String,
    width: u32,
    height: u32,
    min_width: u32,
    min_height: u32,
    resizable: bool,
}

struct HostLock {
    _file: File,
}

fn acquire_lock(runtime_dir: &Path) -> Result<Option<HostLock>, String> {
    let path = lock_path(runtime_dir);
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("Could not create the runtime folder: {e}"))?;
    }
    let mut options = OpenOptions::new();
    options.read(true).write(true).create(true).truncate(false);
    let file = options
        .open(&path)
        .map_err(|e| format!("Could not open the window host lock: {e}"))?;
    match file.try_lock() {
        Ok(()) => Ok(Some(HostLock { _file: file })),
        Err(std::fs::TryLockError::WouldBlock) => Ok(None),
        Err(std::fs::TryLockError::Error(error)) => Err(format!("Could not lock the window host file: {error}")),
    }
}

/// Decode the application icon embedded in the program.
pub fn decode_icon() -> Option<Icon> {
    let decoder = png::Decoder::new(std::io::Cursor::new(ICON_PNG));
    let mut reader = decoder.read_info().ok()?;
    let mut buffer = vec![0u8; reader.output_buffer_size()];
    let info = reader.next_frame(&mut buffer).ok()?;
    let frame = &buffer[..info.buffer_size()];
    let rgba = match info.color_type {
        png::ColorType::Rgba => frame.to_vec(),
        png::ColorType::Rgb => {
            let mut expanded = Vec::with_capacity(frame.len() / 3 * 4);
            for pixel in frame.chunks_exact(3) {
                expanded.extend_from_slice(&[pixel[0], pixel[1], pixel[2], 255]);
            }
            expanded
        }
        _ => return None,
    };
    Icon::from_rgba(rgba, info.width, info.height).ok()
}

/// Base address used to resolve relative bridge addresses: the page address
/// without its query or fragment.
fn base_from_page_url(page_url: &str) -> Result<String, String> {
    let mut url = Url::parse(page_url).map_err(|e| format!("The application address is not valid: {e}"))?;
    if url.scheme() != "http" && url.scheme() != "https" {
        return Err("The application address must use http or https.".to_string());
    }
    url.set_query(None);
    url.set_fragment(None);
    Ok(url.to_string())
}

/// Show a native error dialog when possible and record the message so the
/// launcher can report it.
pub fn fatal_error(runtime_dir: Option<&Path>, message: &str, show_dialog: bool) -> i32 {
    if let Some(runtime_dir) = runtime_dir {
        let _ = fs::create_dir_all(runtime_dir);
        let _ = fs::write(error_path(runtime_dir), format!("{message}\n"));
    }
    eprintln!("formularly-window: {message}");
    if show_dialog && std::env::var_os("FORMULARLY_WINDOW_NO_DIALOG").is_none() {
        let dialog_message = format!("Formularly could not open its window.\n\n{message}");
        let _ = std::panic::catch_unwind(move || {
            rfd::MessageDialog::new()
                .set_level(rfd::MessageLevel::Error)
                .set_title("Formularly")
                .set_description(dialog_message)
                .set_buttons(rfd::MessageButtons::Ok)
                .show();
        });
    }
    STARTUP_FAILURE_EXIT_CODE
}

#[cfg(target_os = "linux")]
fn display_available() -> bool {
    let has_display = std::env::var("DISPLAY").map(|value| !value.trim().is_empty()).unwrap_or(false);
    let has_wayland = std::env::var("WAYLAND_DISPLAY").map(|value| !value.trim().is_empty()).unwrap_or(false);
    has_display || has_wayland
}

fn open_external(platform: &str, url: &str) -> Result<(), String> {
    let valid = external_http_url(url)?;
    let command = external_browser_command(platform, &valid);
    let mut process = Command::new(&command[0]);
    process
        .args(&command[1..])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        process.process_group(0);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        process.creation_flags(0x0800_0000);
    }
    process
        .spawn()
        .map(|_| ())
        .map_err(|e| format!("Could not open the link in the default browser: {e}"))
}

fn native_runtime_error(error: impl std::fmt::Display) -> String {
    if cfg!(target_os = "windows") {
        format!("Formularly could not open its window because the Microsoft Edge WebView2 Runtime is unavailable: {error}")
    } else if cfg!(target_os = "macos") {
        format!("Formularly could not open its window because the system WebKit view is unavailable: {error}")
    } else {
        format!(
            "Formularly could not open its window because the WebKitGTK 4.1 runtime (libwebkit2gtk-4.1-0) is unavailable: {error}"
        )
    }
}

fn focus_window(entry: &WindowEntry) {
    if entry.window.is_minimized() {
        entry.window.set_minimized(false);
    }
    if !entry.window.is_visible() {
        entry.window.set_visible(true);
    }
    entry.window.set_focus();
}

/// Arguments that make the native executable open a document or link, or
/// `None` for an address Formularly does not handle.
#[cfg(target_os = "macos")]
fn open_arguments(url: &Url, runtime_dir: &Path) -> Option<Vec<std::ffi::OsString>> {
    let target = match url.scheme() {
        "file" => url.to_file_path().ok()?.into_os_string(),
        "formularly" => url.as_str().into(),
        _ => return None,
    };
    Some(vec!["open".into(), target, "--state-dir".into(), runtime_dir.into()])
}

#[cfg(target_os = "macos")]
fn open_with_cli(url: &Url, runtime_dir: &Path) {
    let Some(arguments) = open_arguments(url, runtime_dir) else { return };
    let Some(folder) = std::env::current_exe().ok().and_then(|exe| exe.parent().map(Path::to_path_buf)) else { return };
    // The executable is `formularly-bin` inside Formularly.app.
    let Some(program) = ["formularly-bin", "formularly"].iter().map(|name| folder.join(name)).find(|path| path.is_file())
    else {
        return;
    };
    let child = Command::new(program).args(arguments).stdin(Stdio::null()).stdout(Stdio::null()).spawn();
    if let Ok(mut child) = child {
        // It asks this program to show the page, so it is not waited for here.
        std::thread::spawn(move || child.wait());
    }
}

fn default_spec(request: &ControlRequest, url: String, base_url: String) -> WindowSpec {
    WindowSpec {
        url,
        base_url,
        title: request.title.clone().unwrap_or_else(|| DEFAULT_TITLE.to_string()),
        width: request.width.unwrap_or(DEFAULT_WIDTH),
        height: request.height.unwrap_or(DEFAULT_HEIGHT),
        min_width: request.min_width.unwrap_or(DEFAULT_MIN_WIDTH),
        min_height: request.min_height.unwrap_or(DEFAULT_MIN_HEIGHT),
        resizable: true,
    }
}

fn navigation_allowed(candidate: &str, base_url: &str) -> bool {
    if candidate.starts_with("about:") || candidate.starts_with("data:") || candidate.starts_with("blob:") {
        return true;
    }
    match Url::parse(candidate) {
        Ok(url) => crate::bridge::is_allowed_app_url(&url, base_url),
        Err(_) => false,
    }
}

fn create_window(
    target: &EventLoopWindowTarget<HostEvent>,
    proxy: &EventLoopProxy<HostEvent>,
    spec: &WindowSpec,
    label: u64,
    icon: Option<Icon>,
) -> Result<WindowEntry, String> {
    let window = WindowBuilder::new()
        .with_title(spec.title.clone())
        .with_inner_size(LogicalSize::new(spec.width as f64, spec.height as f64))
        .with_min_inner_size(LogicalSize::new(spec.min_width as f64, spec.min_height as f64))
        .with_resizable(spec.resizable)
        .with_window_icon(icon)
        .build(target)
        .map_err(|e| format!("Formularly could not create an application window: {e}"))?;
    let window_id = window.id();
    let base_url = spec.base_url.clone();
    let script = bridge_script(&spec.base_url, platform_name(), PRODUCT_VERSION);

    let ipc_proxy = proxy.clone();
    let ipc_handler = move |request: wry::http::Request<String>| {
        let _ = ipc_proxy.send_event(HostEvent::Bridge { window_id, message: request.body().clone() });
    };

    let title_proxy = proxy.clone();
    let title_handler = move |title: String| {
        if !title.trim().is_empty() {
            let _ = title_proxy.send_event(HostEvent::TitleChanged { window_id, title });
        }
    };

    let navigation_base = base_url.clone();
    let navigation_handler = move |url: String| {
        if navigation_allowed(&url, &navigation_base) {
            true
        } else {
            if is_external_http_url(&url, &navigation_base) {
                if let Ok(valid) = external_http_url(&url) {
                    let _ = open_external(platform_name(), &valid);
                }
            }
            false
        }
    };

    let new_window_proxy = proxy.clone();
    let new_window_base = base_url.clone();
    let new_window_opener = window_id;
    let new_window_handler = move |url: String, features: wry::NewWindowFeatures| {
        let resolved = if url.is_empty() || url == "about:blank" {
            None
        } else {
            resolve_window_url(&new_window_base, Some(&url)).ok()
        };
        if let Some(resolved) = resolved {
            let width = features.size.map(|size| size.width.max(1.0).round() as u32);
            let height = features.size.map(|size| size.height.max(1.0).round() as u32);
            let _ = new_window_proxy.send_event(HostEvent::NewWindow {
                opener_id: new_window_opener,
                url: resolved,
                width,
                height,
            });
        }
        NewWindowResponse::Deny
    };

    let builder = WebViewBuilder::new()
        .with_url(&spec.url)
        .with_initialization_script(script)
        .with_ipc_handler(ipc_handler)
        .with_navigation_handler(navigation_handler)
        .with_new_window_req_handler(new_window_handler)
        .with_document_title_changed_handler(title_handler)
        .with_clipboard(true)
        .with_background_color((238, 242, 247, 255));

    #[cfg(any(target_os = "windows", target_os = "macos"))]
    let webview = builder.build(&window).map_err(native_runtime_error)?;
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    let webview = {
        use tao::platform::unix::WindowExtUnix;
        use wry::WebViewBuilderExtUnix;
        let vbox = window
            .default_vbox()
            .ok_or_else(|| "The application window has no content area for the web view.".to_string())?;
        builder.build_gtk(vbox).map_err(native_runtime_error)?
    };

    Ok(WindowEntry { window, webview, label, base_url })
}

fn evaluate_response(entry: &WindowEntry, id: &str, response: &Value) {
    let script = resolve_script(id, response);
    let _ = entry.webview.evaluate_script(&script);
}

fn save_file_dialog(entry: &WindowEntry, request: &BridgeRequest) -> Value {
    let bytes = match decode_file_data(request.params.get("data"), request.param_str("encoding")) {
        Ok(bytes) => bytes,
        Err(message) => return error_response(message),
    };
    let filters = parse_filters(request.params.get("filters"));
    let suggested = request
        .param_str("suggestedName")
        .map(sanitize_file_name)
        .unwrap_or_else(|| "equation.eqe".to_string());
    let title = request.param_str("title").unwrap_or("Save file");
    let mut dialog = rfd::FileDialog::new()
        .set_title(title)
        .set_file_name(&suggested)
        .set_parent(&entry.window);
    for (name, extensions) in filters {
        dialog = dialog.add_filter(name, &extensions);
    }
    match dialog.save_file() {
        None => canceled_response(),
        Some(path) => match fs::write(&path, &bytes) {
            Ok(()) => json!({ "ok": true, "path": path.to_string_lossy() }),
            Err(error) => error_response(format!("Could not save {}: {error}", path.display())),
        },
    }
}

fn open_file_dialog(entry: &WindowEntry, request: &BridgeRequest) -> Value {
    let filters = parse_filters(request.params.get("filters"));
    let title = request.param_str("title").unwrap_or("Open file");
    let multiple = request.param_bool("multiple").unwrap_or(false);
    let mut dialog = rfd::FileDialog::new().set_title(title).set_parent(&entry.window);
    for (name, extensions) in filters {
        dialog = dialog.add_filter(name, &extensions);
    }
    let paths: Vec<std::path::PathBuf> = if multiple {
        dialog.pick_files().unwrap_or_default()
    } else {
        dialog.pick_file().into_iter().collect()
    };
    if paths.is_empty() {
        return canceled_response();
    }
    let mut files = Vec::new();
    for path in paths {
        let metadata = match fs::metadata(&path) {
            Ok(metadata) => metadata,
            Err(error) => return error_response(format!("Could not read {}: {error}", path.display())),
        };
        if metadata.len() > MAX_OPEN_FILE_BYTES {
            return error_response(format!("{} is too large to open.", path.display()));
        }
        let bytes = match fs::read(&path) {
            Ok(bytes) => bytes,
            Err(error) => return error_response(format!("Could not read {}: {error}", path.display())),
        };
        files.push(file_entry_json(&path, &bytes));
    }
    json!({ "ok": true, "files": files })
}

struct HostState {
    windows: HashMap<WindowId, WindowEntry>,
    order: Vec<WindowId>,
    main_window: Option<WindowId>,
    next_label: u64,
    runtime_dir: std::path::PathBuf,
    base_url: String,
    shutdown_on_exit: bool,
    icon: Option<Icon>,
    stop_listener: Arc<AtomicBool>,
    listener_thread: Option<JoinHandle<()>>,
    record_path: std::path::PathBuf,
    finished: bool,
}

impl HostState {
    fn close_window(&mut self, window_id: WindowId) {
        self.windows.remove(&window_id);
        self.order.retain(|id| *id != window_id);
        if self.main_window == Some(window_id) {
            self.main_window = self.order.last().copied();
        }
    }

    fn focus_target(&mut self) -> Option<WindowId> {
        if let Some(main) = self.main_window.filter(|id| self.windows.contains_key(id)) {
            return Some(main);
        }
        self.order.last().copied().filter(|id| self.windows.contains_key(id))
    }

    fn focus_existing(&mut self) -> bool {
        if let Some(id) = self.focus_target() {
            if let Some(entry) = self.windows.get(&id) {
                focus_window(entry);
                return true;
            }
        }
        false
    }

    fn add_window(&mut self, entry: WindowEntry, is_main: bool) {
        let id = entry.window.id();
        self.order.push(id);
        if is_main || self.main_window.is_none() {
            self.main_window = Some(id);
        }
        self.windows.insert(id, entry);
    }

    fn prepare_spec(&self, request: &ControlRequest, url: String, base_hint: Option<&str>) -> Result<WindowSpec, String> {
        let base_url = match base_hint {
            Some(base) if !base.is_empty() => base_from_page_url(base)?,
            _ => base_from_page_url(&url)?,
        };
        Ok(default_spec(request, url, base_url))
    }

    fn create_from_request(
        &mut self,
        request: &ControlRequest,
        target: &EventLoopWindowTarget<HostEvent>,
        proxy: &EventLoopProxy<HostEvent>,
        is_main: bool,
    ) -> Result<u64, String> {
        let url = request
            .url
            .as_deref()
            .map(str::trim)
            .filter(|url| !url.is_empty())
            .ok_or_else(|| "The window request has no address.".to_string())?;
        let resolved = resolve_window_url(&self.base_url, Some(url))?;
        let spec = self.prepare_spec(request, resolved, None)?;
        self.spawn_spec(spec, target, proxy, is_main)
    }

    fn spawn_spec(
        &mut self,
        spec: WindowSpec,
        target: &EventLoopWindowTarget<HostEvent>,
        proxy: &EventLoopProxy<HostEvent>,
        is_main: bool,
    ) -> Result<u64, String> {
        let label = self.next_label;
        let entry = create_window(target, proxy, &spec, label, self.icon.clone())?;
        self.next_label += 1;
        focus_window(&entry);
        let created_label = entry.label;
        self.add_window(entry, is_main);
        Ok(created_label)
    }

    fn finish(&mut self, control_flow: &mut ControlFlow, exit_code: i32) {
        if self.finished {
            return;
        }
        self.finished = true;
        self.stop_listener.store(true, Ordering::SeqCst);
        remove_record(&self.record_path);
        if let Some(join) = self.listener_thread.take() {
            let _ = join.join();
        }
        *control_flow = ControlFlow::ExitWithCode(exit_code);
    }

    fn handle_control(
        &mut self,
        request: ControlRequest,
        target: &EventLoopWindowTarget<HostEvent>,
        proxy: &EventLoopProxy<HostEvent>,
        _control_flow: &mut ControlFlow,
    ) -> ControlResponse {
        match request.action {
            WindowAction::Ping => ControlResponse::ok("pong"),
            WindowAction::Focus => {
                if self.focus_existing() {
                    ControlResponse::ok("focused")
                } else {
                    match self.create_from_request(&request, target, proxy, true) {
                        Ok(label) => ControlResponse::ok_with_window("created", label),
                        Err(message) => ControlResponse::error(message),
                    }
                }
            }
            WindowAction::OpenNew => match self.create_from_request(&request, target, proxy, false) {
                Ok(label) => ControlResponse::ok_with_window("created", label),
                Err(message) => ControlResponse::error(message),
            },
            WindowAction::Open => {
                if let Some(id) = self.focus_target() {
                    let Some(url) = request.url.as_deref().map(str::trim).filter(|url| !url.is_empty()) else {
                        return ControlResponse::error("The window request has no address.");
                    };
                    let base_url = match self.windows.get(&id) {
                        Some(entry) => entry.base_url.clone(),
                        None => self.base_url.clone(),
                    };
                    let resolved = match resolve_window_url(&base_url, Some(url)) {
                        Ok(resolved) => resolved,
                        Err(message) => return ControlResponse::error(message),
                    };
                    let loaded = match self.windows.get(&id) {
                        Some(entry) => entry.webview.load_url(&resolved).map_err(|e| format!("Could not load the page: {e}")),
                        None => Ok(()),
                    };
                    match loaded {
                        Ok(()) => {
                            if let Some(entry) = self.windows.get(&id) {
                                focus_window(entry);
                            }
                            ControlResponse::ok("focused")
                        }
                        Err(message) => ControlResponse::error(message),
                    }
                } else {
                    match self.create_from_request(&request, target, proxy, true) {
                        Ok(label) => ControlResponse::ok_with_window("created", label),
                        Err(message) => ControlResponse::error(message),
                    }
                }
            }
            WindowAction::Exit => ControlResponse::ok("exiting"),
        }
    }

    fn handle_bridge(
        &mut self,
        window_id: WindowId,
        message: &str,
        target: &EventLoopWindowTarget<HostEvent>,
        proxy: &EventLoopProxy<HostEvent>,
        control_flow: &mut ControlFlow,
    ) {
        let Some(entry) = self.windows.get(&window_id) else { return };
        let base_url = entry.base_url.clone();
        let label = entry.label;
        let parsed = match parse_bridge_message(message) {
            Ok(parsed) => parsed,
            Err(error_message) => {
                if let Ok(value) = serde_json::from_str::<Value>(message) {
                    let id = match value.get("id") {
                        Some(Value::String(id)) => Some(id.clone()),
                        Some(Value::Number(number)) => Some(number.to_string()),
                        _ => None,
                    };
                    if let Some(id) = id {
                        if let Some(entry) = self.windows.get(&window_id) {
                            evaluate_response(entry, &id, &error_response(error_message));
                        }
                    }
                }
                return;
            }
        };

        let mut close_after = false;
        let mut exit_after = false;
        let _ = target;
        let response = match parsed.action.as_str() {
            "info" => json!({
                "ok": true,
                "host": "native",
                "platform": platform_name(),
                "version": PRODUCT_VERSION,
                "baseUrl": base_url,
                "windowId": label,
            }),
            "saveFile" => match self.windows.get(&window_id) {
                Some(entry) => save_file_dialog(entry, &parsed),
                None => error_response("The window is no longer open."),
            },
            "openFile" => match self.windows.get(&window_id) {
                Some(entry) => open_file_dialog(entry, &parsed),
                None => error_response("The window is no longer open."),
            },
            "print" => match self.windows.get(&window_id) {
                Some(entry) => match entry.webview.print() {
                    Ok(()) => json!({ "ok": true }),
                    Err(error) => error_response(format!("Could not print the window: {error}")),
                },
                None => error_response("The window is no longer open."),
            },
            "setTitle" => match self.windows.get(&window_id) {
                Some(entry) => match parsed.param_str("title") {
                    Some(title) if !title.trim().is_empty() => {
                        entry.window.set_title(title);
                        json!({ "ok": true })
                    }
                    _ => error_response("The title is empty."),
                },
                None => error_response("The window is no longer open."),
            },
            "openWindow" => {
                let requested = parsed.param_str("url");
                match resolve_window_url(&base_url, requested) {
                    Ok(resolved) => {
                        let mut window_request = ControlRequest::action(WindowAction::OpenNew);
                        window_request.url = Some(resolved.clone());
                        window_request.title = parsed.param_str("title").map(str::to_string);
                        window_request.width = parsed.param_u32("width");
                        window_request.height = parsed.param_u32("height");
                        window_request.min_width = parsed.param_u32("minWidth");
                        window_request.min_height = parsed.param_u32("minHeight");
                        let base = base_from_page_url(&resolved).unwrap_or_else(|_| base_url.clone());
                        let spec = WindowSpec {
                            url: resolved,
                            base_url: base,
                            title: window_request.title.clone().unwrap_or_else(|| DEFAULT_TITLE.to_string()),
                            width: window_request.width.unwrap_or(DEFAULT_WIDTH),
                            height: window_request.height.unwrap_or(DEFAULT_HEIGHT),
                            min_width: window_request.min_width.unwrap_or(DEFAULT_MIN_WIDTH),
                            min_height: window_request.min_height.unwrap_or(DEFAULT_MIN_HEIGHT),
                            resizable: parsed.param_bool("resizable").unwrap_or(true),
                        };
                        match self.spawn_spec(spec, target, proxy, false) {
                            Ok(new_label) => json!({ "ok": true, "windowId": new_label }),
                            Err(message) => error_response(message),
                        }
                    }
                    Err(message) => error_response(message),
                }
            }
            "closeWindow" => {
                close_after = true;
                json!({ "ok": true })
            }
            "exit" => {
                // Unsaved documents live in the main window: a Quit from a
                // detached window lets the main window ask about them.
                #[cfg(target_os = "macos")]
                let asked_elsewhere = self.main_window != Some(window_id) && self.quit_through_page(proxy);
                #[cfg(not(target_os = "macos"))]
                let asked_elsewhere = false;
                exit_after = !asked_elsewhere;
                json!({ "ok": true })
            }
            "openExternal" => match parsed.param_str("url") {
                Some(url) => match open_external(platform_name(), url) {
                    Ok(()) => json!({ "ok": true }),
                    Err(message) => error_response(message),
                },
                None => error_response("The link is missing."),
            },
            other => error_response(format!("Unknown window action: {other}")),
        };

        if let Some(entry) = self.windows.get(&window_id) {
            evaluate_response(entry, &parsed.id, &response);
        }
        if close_after {
            self.close_and_finish(window_id, control_flow);
        }
        if exit_after {
            let _ = proxy.send_event(HostEvent::ExitReady);
        }
        let _ = control_flow;
    }

    /// Close a window; the program ends with its last window.
    fn close_and_finish(&mut self, window_id: WindowId, control_flow: &mut ControlFlow) {
        self.close_window(window_id);
        if self.windows.is_empty() {
            if self.shutdown_on_exit {
                let runtime_dir = self.runtime_dir.clone();
                let _ = shutdown_local_server(&runtime_dir);
            }
            self.finish(control_flow, 0);
        }
    }

    /// Close button of a window. The main window holds the open documents, so
    /// its page asks about unsaved ones first and then closes the window.
    #[cfg(target_os = "macos")]
    fn close_requested(&mut self, window_id: WindowId, proxy: &EventLoopProxy<HostEvent>, control_flow: &mut ControlFlow) {
        let asked = self.main_window == Some(window_id)
            && self.offer_to_page(window_id, &menu_macos::page_command_script("closeWindow"), proxy, move || {
                HostEvent::CloseWindow { window_id }
            });
        if !asked {
            self.close_and_finish(window_id, control_flow);
        }
    }

    /// Run a script in a window's page. The page answers `true` when it took
    /// the command; otherwise the event of `not_taken` follows.
    #[cfg(target_os = "macos")]
    fn offer_to_page(
        &self,
        window_id: WindowId,
        script: &str,
        proxy: &EventLoopProxy<HostEvent>,
        not_taken: impl Fn() -> HostEvent + Send + 'static,
    ) -> bool {
        let Some(entry) = self.windows.get(&window_id) else { return false };
        let answer = proxy.clone();
        entry
            .webview
            .evaluate_script_with_callback(script, move |result| {
                if result.trim() != "true" {
                    let _ = answer.send_event(not_taken());
                }
            })
            .is_ok()
    }

    /// Run Exit in the main window, which asks to save unsaved documents.
    #[cfg(target_os = "macos")]
    fn quit_through_page(&mut self, proxy: &EventLoopProxy<HostEvent>) -> bool {
        let Some(id) = self.focus_target() else { return false };
        if let Some(entry) = self.windows.get(&id) {
            focus_window(entry);
        }
        let command = MenuCommand::Quit;
        self.offer_to_page(id, &command.page_script(), proxy, move || HostEvent::MenuNotTaken { window_id: id, command })
    }

    #[cfg(target_os = "macos")]
    fn handle_menu(&mut self, command: MenuCommand, proxy: &EventLoopProxy<HostEvent>) {
        if command == MenuCommand::Quit {
            if !self.quit_through_page(proxy) {
                let _ = proxy.send_event(HostEvent::ExitReady);
            }
            return;
        }
        let focused = self.windows.iter().find(|(_, entry)| entry.window.is_focused()).map(|(id, _)| *id);
        match focused {
            Some(id) => {
                let not_taken = move || HostEvent::MenuNotTaken { window_id: id, command };
                if !self.offer_to_page(id, &command.page_script(), proxy, not_taken) {
                    let _ = proxy.send_event(not_taken());
                }
            }
            None => menu_macos::perform_native(command),
        }
    }

    fn handle_event(
        &mut self,
        event: HostEvent,
        target: &EventLoopWindowTarget<HostEvent>,
        proxy: &EventLoopProxy<HostEvent>,
        control_flow: &mut ControlFlow,
    ) {
        match event {
            HostEvent::Control { request, reply } => {
                let response = self.handle_control(request, target, proxy, control_flow);
                let _ = reply.send(response);
            }
            HostEvent::Bridge { window_id, message } => {
                self.handle_bridge(window_id, &message, target, proxy, control_flow);
            }
            HostEvent::NewWindow { opener_id, url, width, height } => {
                let base_url = self
                    .windows
                    .get(&opener_id)
                    .map(|entry| entry.base_url.clone())
                    .unwrap_or_else(|| self.base_url.clone());
                let resolved = match resolve_window_url(&base_url, Some(&url)) {
                    Ok(resolved) => resolved,
                    Err(_) => return,
                };
                if is_external_http_url(&resolved, &base_url) {
                    let _ = open_external(platform_name(), &resolved);
                    return;
                }
                let spec = WindowSpec {
                    url: resolved.clone(),
                    base_url: base_from_page_url(&resolved).unwrap_or_else(|_| base_url),
                    title: DEFAULT_TITLE.to_string(),
                    width: width.unwrap_or(DEFAULT_WIDTH),
                    height: height.unwrap_or(DEFAULT_HEIGHT),
                    min_width: DEFAULT_MIN_WIDTH,
                    min_height: DEFAULT_MIN_HEIGHT,
                    resizable: true,
                };
                let _ = self.spawn_spec(spec, target, proxy, false);
            }
            HostEvent::TitleChanged { window_id, title } => {
                if let Some(entry) = self.windows.get(&window_id) {
                    entry.window.set_title(&title);
                }
            }
            HostEvent::ExitReady => {
                let runtime_dir = self.runtime_dir.clone();
                self.windows.clear();
                self.order.clear();
                self.main_window = None;
                let _ = shutdown_local_server(&runtime_dir);
                self.finish(control_flow, 0);
            }
            #[cfg(target_os = "macos")]
            HostEvent::Menu(command) => self.handle_menu(command, proxy),
            // The page is not loaded or has no use for the command.
            #[cfg(target_os = "macos")]
            HostEvent::MenuNotTaken { window_id, command } => match command {
                MenuCommand::Quit => {
                    let _ = proxy.send_event(HostEvent::ExitReady);
                }
                MenuCommand::Close => self.close_and_finish(window_id, control_flow),
                _ => menu_macos::perform_native(command),
            },
            #[cfg(target_os = "macos")]
            HostEvent::CloseWindow { window_id } => self.close_and_finish(window_id, control_flow),
        }
    }
}

fn read_control_line(stream: &mut TcpStream) -> Result<String, String> {
    let mut bytes = Vec::new();
    let mut chunk = [0u8; 1024];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(count) => {
                bytes.extend_from_slice(&chunk[..count]);
                if bytes.len() > MAX_CONTROL_BYTES {
                    return Err("The request is too large.".to_string());
                }
                if bytes.contains(&b'\n') {
                    break;
                }
            }
            Err(error) => return Err(format!("Could not read the request: {error}")),
        }
    }
    String::from_utf8(bytes).map_err(|_| "The request is not UTF-8.".to_string())
}

fn write_control_line(stream: &mut TcpStream, response: &ControlResponse) {
    if let Ok(mut text) = serde_json::to_string(response) {
        text.push('\n');
        let _ = stream.write_all(text.as_bytes());
        let _ = stream.flush();
        let _ = stream.shutdown(std::net::Shutdown::Write);
    }
}

fn spawn_control_listener(
    listener: TcpListener,
    secret: String,
    proxy: EventLoopProxy<HostEvent>,
    stop: Arc<AtomicBool>,
) -> Option<JoinHandle<()>> {
    let _ = listener.set_nonblocking(true);
    std::thread::Builder::new()
        .name("formularly-window-control".to_string())
        .spawn(move || {
            while !stop.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((mut stream, _)) => {
                        let _ = stream.set_nonblocking(false);
                        let _ = stream.set_read_timeout(Some(Duration::from_secs(4)));
                        let _ = stream.set_write_timeout(Some(Duration::from_secs(4)));
                        let _ = stream.set_nodelay(true);
                        let secret = secret.clone();
                        let proxy = proxy.clone();
                        std::thread::spawn(move || {
                            let proxy_ack = proxy.clone();
                            let mut is_exit = false;
                            let response = match read_control_line(&mut stream)
                                .and_then(|line| serde_json::from_str::<ControlRequest>(line.trim()).map_err(|e| format!("The request is not valid JSON: {e}")))
                            {
                                Ok(request) if request.secret.as_deref() == Some(secret.as_str()) => {
                                    if request.action == WindowAction::Ping {
                                        ControlResponse::ok("pong")
                                    } else {
                                        is_exit = request.action == WindowAction::Exit;
                                        let (reply_tx, reply_rx) = mpsc::sync_channel(1);
                                        if proxy.send_event(HostEvent::Control { request, reply: reply_tx }).is_err() {
                                            ControlResponse::error("The window host is closing.")
                                        } else {
                                            match reply_rx.recv_timeout(Duration::from_secs(30)) {
                                                Ok(response) => response,
                                                Err(_) => ControlResponse::error("The window host did not answer."),
                                            }
                                        }
                                    }
                                }
                                Ok(_) => ControlResponse::error("The request was refused."),
                                Err(message) => ControlResponse::error(message),
                            };
                            write_control_line(&mut stream, &response);
                            if is_exit && response.ok {
                                let _ = proxy_ack.send_event(HostEvent::ExitReady);
                            }
                        });
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        std::thread::sleep(Duration::from_millis(25));
                    }
                    Err(_) => break,
                }
            }
        })
        .ok()
}

/// Run the window host until its last window closes.
pub fn run_host(invocation: HostInvocation) -> i32 {
    let HostInvocation { state_dir, request } = invocation;
    let runtime_dir = state_dir;
    if let Err(message) = fs::create_dir_all(&runtime_dir) {
        return fatal_error(None, &format!("Could not create {}: {message}", runtime_dir.display()), false);
    }
    // WebView2 keeps its profile beside the program unless told otherwise,
    // and the installed program folder cannot be written by a normal user
    // (WebView2 then fails with "Access is denied"). Keep the profile in the
    // user's own runtime folder, shared by every window of this host.
    #[cfg(target_os = "windows")]
    if std::env::var_os("WEBVIEW2_USER_DATA_FOLDER").is_none() {
        let profile = runtime_dir.join("webview2");
        if let Err(message) = fs::create_dir_all(&profile) {
            return fatal_error(Some(&runtime_dir), &format!("Could not create {}: {message}", profile.display()), false);
        }
        std::env::set_var("WEBVIEW2_USER_DATA_FOLDER", &profile);
    }
    #[cfg(target_os = "linux")]
    if !display_available() {
        return fatal_error(
            Some(&runtime_dir),
            "Formularly could not open its window because no graphical display is available (DISPLAY and WAYLAND_DISPLAY are not set).",
            false,
        );
    }

    let lock = match acquire_lock(&runtime_dir) {
        Ok(Some(lock)) => lock,
        Ok(None) => {
            // Another host is already starting or running. Hand the request
            // to it instead of creating a second set of windows.
            return match formularly_window_ipc::send_control(&runtime_dir, &request, Duration::from_secs(10)) {
                Ok(_) => 0,
                Err(error) => fatal_error(Some(&runtime_dir), &error.message(), false),
            };
        }
        Err(message) => return fatal_error(Some(&runtime_dir), &message, false),
    };

    let initial_url = match (request.action, request.url.as_deref()) {
        (WindowAction::Ping, _) | (WindowAction::Exit, _) => {
            return fatal_error(Some(&runtime_dir), "The window host needs a window address to start.", false);
        }
        (_, Some(url)) if !url.trim().is_empty() => url.trim().to_string(),
        _ => return fatal_error(Some(&runtime_dir), "The window host needs a window address to start.", false),
    };
    let base_url = match base_from_page_url(&initial_url) {
        Ok(base) => base,
        Err(message) => return fatal_error(Some(&runtime_dir), &message, false),
    };

    let event_loop = match std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        EventLoopBuilder::<HostEvent>::with_user_event().build()
    })) {
        Ok(event_loop) => event_loop,
        Err(_) => {
            return fatal_error(
                Some(&runtime_dir),
                "Formularly could not connect to the graphical display. Check that a desktop session is running and that DISPLAY or WAYLAND_DISPLAY is set.",
                false,
            );
        }
    };
    let proxy = event_loop.create_proxy();

    let listener = match TcpListener::bind(("127.0.0.1", 0)) {
        Ok(listener) => listener,
        Err(error) => return fatal_error(Some(&runtime_dir), &format!("Could not start the window control channel: {error}"), true),
    };
    let port = match listener.local_addr() {
        Ok(address) => address.port(),
        Err(error) => return fatal_error(Some(&runtime_dir), &format!("Could not read the window control address: {error}"), true),
    };
    let secret = match new_secret() {
        Ok(secret) => secret,
        Err(message) => return fatal_error(Some(&runtime_dir), &message, true),
    };
    let stop_listener = Arc::new(AtomicBool::new(false));
    let listener_thread = spawn_control_listener(listener, secret.clone(), proxy.clone(), stop_listener.clone());

    let icon = decode_icon();
    let spec = default_spec(&request, initial_url.clone(), base_url.clone());
    let entry = match create_window(&event_loop, &proxy, &spec, 1, icon.clone()) {
        Ok(entry) => entry,
        Err(message) => {
            stop_listener.store(true, Ordering::SeqCst);
            return fatal_error(Some(&runtime_dir), &message, true);
        }
    };
    let record_path = record_path(&runtime_dir);
    let record = WindowHostRecord::new(port, secret, base_url.clone());
    if let Err(message) = write_record(&record_path, &record) {
        stop_listener.store(true, Ordering::SeqCst);
        return fatal_error(Some(&runtime_dir), &message, true);
    }

    let mut state = HostState {
        windows: HashMap::new(),
        order: Vec::new(),
        main_window: None,
        next_label: 2,
        runtime_dir: runtime_dir.clone(),
        base_url,
        shutdown_on_exit: request.shutdown_on_exit.unwrap_or(false),
        icon,
        stop_listener,
        listener_thread,
        record_path,
        finished: false,
    };
    focus_window(&entry);
    state.add_window(entry, true);
    let _lock = lock;

    #[cfg(target_os = "macos")]
    let mut _menu_target = None; // Held here because the menu does not keep it alive.

    event_loop.run(move |event, target, control_flow| {
        *control_flow = ControlFlow::Wait;
        match event {
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                window_id,
                ..
            } => {
                #[cfg(target_os = "macos")]
                state.close_requested(window_id, &proxy, control_flow);
                #[cfg(not(target_os = "macos"))]
                state.close_and_finish(window_id, control_flow);
            }
            // While this program runs, macOS sends it the documents and links
            // the user opens; the native executable delivers them to the page.
            #[cfg(target_os = "macos")]
            Event::Opened { urls } => {
                for url in urls {
                    open_with_cli(&url, &state.runtime_dir);
                }
                state.focus_existing();
            }
            #[cfg(target_os = "macos")]
            Event::NewEvents(tao::event::StartCause::Init) => {
                let menu_proxy = proxy.clone();
                _menu_target = menu_macos::install(Box::new(move |command| {
                    let _ = menu_proxy.send_event(HostEvent::Menu(command));
                }));
            }
            Event::UserEvent(user_event) => {
                state.handle_event(user_event, target, &proxy, control_flow);
            }
            _ => {}
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn icon_decodes_to_an_rgba_window_icon() {
        let icon = decode_icon();
        assert!(icon.is_some());
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn opened_documents_and_links_go_to_the_native_executable() {
        let runtime = Path::new("/tmp/run time");
        let arguments = |address: &str| open_arguments(&Url::parse(address).unwrap(), runtime);
        let expected = |target: &str| Some(["open", target, "--state-dir", "/tmp/run time"].map(std::ffi::OsString::from).to_vec());
        assert_eq!(arguments("file:///Users/me/My%20Equation.eqe"), expected("/Users/me/My Equation.eqe"));
        assert_eq!(arguments("formularly://equation/eq_1?rev=2"), expected("formularly://equation/eq_1?rev=2"));
        assert_eq!(arguments("https://example.com/a.eqe"), None);
    }

    #[test]
    fn page_base_removes_query_and_fragment() {
        assert_eq!(base_from_page_url("http://127.0.0.1:8123/app/#open=x").unwrap(), "http://127.0.0.1:8123/app/");
        assert_eq!(base_from_page_url("http://127.0.0.1:8123/?focus=calc").unwrap(), "http://127.0.0.1:8123/");
        assert!(base_from_page_url("file:///tmp/x").is_err());
    }

    #[test]
    fn navigation_allows_local_pages_and_blocks_external_sites() {
        let base = "http://127.0.0.1:8123/";
        assert!(navigation_allowed("http://127.0.0.1:8123/index.html", base));
        assert!(navigation_allowed("http://localhost:9000/", base));
        assert!(navigation_allowed("about:blank", base));
        assert!(!navigation_allowed("https://example.com/", base));
        assert!(!navigation_allowed("file:///etc/passwd", base));
        assert!(!navigation_allowed("javascript:alert(1)", base));
    }

    #[test]
    fn record_path_and_error_path_are_in_the_runtime_folder() {
        let dir = Path::new("/tmp/formularly-runtime");
        assert_eq!(record_path(dir), dir.join(formularly_window_ipc::WINDOW_RECORD_FILE));
        assert_eq!(error_path(dir), dir.join(formularly_window_ipc::WINDOW_ERROR_FILE));
        assert_eq!(lock_path(dir), dir.join(formularly_window_ipc::WINDOW_LOCK_FILE));
    }
}
