//! The protocol between the web application and the native window host.
//!
//! The host injects a small script into every window that creates
//! `window.formularlyDesktop`. Its methods send one JSON message through the
//! webview's IPC channel and return a promise resolved by the host through
//! `window.__formularlyNativeResolve`. Everything in this module is pure: it
//! parses and validates messages, resolves addresses relative to the local
//! application address and builds the injected script, so the rules can be
//! tested without a display or a webview.

use serde_json::{json, Value};
use std::path::Path;
use url::{Host, Url};

pub const MAX_MESSAGE_BYTES: usize = 256 * 1024 * 1024;
pub const MAX_OPEN_FILE_BYTES: u64 = 64 * 1024 * 1024;

/// One parsed message from the injected bridge script.
#[derive(Debug, Clone, PartialEq)]
pub struct BridgeRequest {
    pub id: String,
    pub action: String,
    pub params: Value,
}

impl BridgeRequest {
    pub fn param_str(&self, name: &str) -> Option<&str> {
        self.params.get(name).and_then(Value::as_str)
    }

    pub fn param_bool(&self, name: &str) -> Option<bool> {
        self.params.get(name).and_then(Value::as_bool)
    }

    pub fn param_u32(&self, name: &str) -> Option<u32> {
        self.params.get(name).and_then(Value::as_u64).and_then(|value| u32::try_from(value).ok())
    }
}

/// Parse and validate one message sent by the injected script.
pub fn parse_bridge_message(text: &str) -> Result<BridgeRequest, String> {
    if text.len() > MAX_MESSAGE_BYTES {
        return Err("The request is too large.".to_string());
    }
    let value: Value = serde_json::from_str(text).map_err(|e| format!("The window request is not valid JSON: {e}"))?;
    let id = match value.get("id") {
        Some(Value::String(id)) if !id.is_empty() && id.len() <= 128 => id.clone(),
        Some(Value::Number(number)) => number.to_string(),
        _ => return Err("The window request has no id.".to_string()),
    };
    let action = value
        .get("action")
        .and_then(Value::as_str)
        .filter(|action| !action.is_empty() && action.len() <= 64)
        .ok_or_else(|| "The window request has no action.".to_string())?
        .to_string();
    let params = value.get("params").cloned().unwrap_or_else(|| json!({}));
    if !params.is_object() {
        return Err("The window request parameters must be an object.".to_string());
    }
    Ok(BridgeRequest { id, action, params })
}

/// True when the URL host is a loopback address or `localhost`.
pub fn is_loopback_host(url: &Url) -> bool {
    match url.host() {
        Some(Host::Ipv4(address)) => address.is_loopback(),
        Some(Host::Ipv6(address)) => address.is_loopback(),
        Some(Host::Domain(name)) => {
            let name = name.trim_end_matches('.').to_ascii_lowercase();
            name == "localhost" || name.ends_with(".localhost")
        }
        None => false,
    }
}

/// True when the address may be loaded in a Formularly window: the same
/// origin as the page that made the request, or any loopback address.
pub fn is_allowed_app_url(candidate: &Url, base_url: &str) -> bool {
    if candidate.scheme() != "http" && candidate.scheme() != "https" {
        return false;
    }
    if !candidate.username().is_empty() || candidate.password().is_some() {
        return false;
    }
    if is_loopback_host(candidate) {
        return true;
    }
    match Url::parse(base_url) {
        Ok(base) => base.origin() == candidate.origin(),
        Err(_) => false,
    }
}

/// Resolve a bridge or window request address against the window's base
/// address. Relative paths, queries and fragments are allowed; other schemes
/// and non-local addresses are refused.
pub fn resolve_window_url(base_url: &str, requested: Option<&str>) -> Result<String, String> {
    let base = Url::parse(base_url).map_err(|e| format!("The application address is not valid: {e}"))?;
    if base.scheme() != "http" && base.scheme() != "https" {
        return Err("The application address must use http or https.".to_string());
    }
    let requested = requested.unwrap_or("").trim();
    if requested.is_empty() {
        return Ok(base.to_string());
    }
    if requested.starts_with("formularly:") {
        return Err("Formularly links are handled by the application, not opened as a window address.".to_string());
    }
    let resolved = base.join(requested).map_err(|e| format!("The window address is not valid: {e}"))?;
    if !is_allowed_app_url(&resolved, base_url) {
        return Err(format!("Only local Formularly addresses can open in a window: {resolved}"));
    }
    Ok(resolved.to_string())
}

/// Resolve an address for an external browser link. Only http and https are
/// accepted; the caller never uses this for the application window.
pub fn external_http_url(raw: &str) -> Result<String, String> {
    let url = Url::parse(raw.trim()).map_err(|e| format!("The link is not valid: {e}"))?;
    if url.scheme() != "http" && url.scheme() != "https" {
        return Err("Only http and https links can open in the default browser.".to_string());
    }
    if url.host().is_none() {
        return Err("The link has no host.".to_string());
    }
    Ok(url.to_string())
}

/// True when `candidate` is an http(s) link to somewhere other than the local
/// application.
pub fn is_external_http_url(candidate: &str, base_url: &str) -> bool {
    match Url::parse(candidate) {
        Ok(url) => (url.scheme() == "http" || url.scheme() == "https") && !is_allowed_app_url(&url, base_url),
        Err(_) => false,
    }
}

/// Clean a suggested file name for a save dialog: no directory parts and no
/// control characters.
pub fn sanitize_file_name(input: &str) -> String {
    let trimmed = input.trim();
    let mut out = String::new();
    for ch in trimmed.chars() {
        if ch.is_control() || matches!(ch, '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|') {
            out.push('_');
        } else {
            out.push(ch);
        }
    }
    let out = out.trim().trim_matches('.').to_string();
    if out.is_empty() {
        "equation.eqe".to_string()
    } else if out.len() > 180 {
        let mut shortened = out.chars().take(180).collect::<String>();
        shortened = shortened.trim_end().to_string();
        if shortened.is_empty() {
            "equation.eqe".to_string()
        } else {
            shortened
        }
    } else {
        out
    }
}

/// Read dialog filters from a bridge parameter. Extensions are stored without
/// their leading dot; invalid entries are ignored.
pub fn parse_filters(value: Option<&Value>) -> Vec<(String, Vec<String>)> {
    let Some(items) = value.and_then(Value::as_array) else { return Vec::new() };
    let mut filters = Vec::new();
    for item in items {
        let name = item.get("name").and_then(Value::as_str).unwrap_or("Files").trim().to_string();
        let name = if name.is_empty() { "Files".to_string() } else { name };
        let mut extensions = Vec::new();
        if let Some(list) = item.get("extensions").and_then(Value::as_array) {
            for extension in list {
                let Some(text) = extension.as_str() else { continue };
                let extension = text.trim().trim_start_matches('.').to_ascii_lowercase();
                if !extension.is_empty()
                    && extension.len() <= 16
                    && extension.chars().all(|ch| ch.is_ascii_alphanumeric() || ch == '_' || ch == '-' || ch == '+')
                {
                    extensions.push(extension);
                }
            }
        }
        if !extensions.is_empty() {
            filters.push((name, extensions));
        }
    }
    filters
}

/// Decode the `data` parameter of `saveFile`. `encoding` is `utf8` (default)
/// or `base64`.
pub fn decode_file_data(value: Option<&Value>, encoding: Option<&str>) -> Result<Vec<u8>, String> {
    let Some(text) = value.and_then(Value::as_str) else {
        return Err("The request has no file data.".to_string());
    };
    match encoding.unwrap_or("utf8").to_ascii_lowercase().as_str() {
        "utf8" | "utf-8" | "text" => Ok(text.as_bytes().to_vec()),
        "base64" => {
            use base64::Engine as _;
            base64::engine::general_purpose::STANDARD
                .decode(text.as_bytes())
                .map_err(|e| format!("The file data is not valid base64: {e}"))
        }
        other => Err(format!("Unsupported data encoding: {other}")),
    }
}

/// The MIME type recorded for an opened file, from its extension.
pub fn mime_for_path(path: &Path) -> &'static str {
    match path.extension().and_then(|value| value.to_str()).map(|value| value.to_ascii_lowercase()).as_deref() {
        Some("eqe") | Some("fqeq") | Some("json") => "application/json",
        Some("tex") | Some("latex") | Some("txt") | Some("eqp") => "text/plain",
        Some("svg") => "image/svg+xml",
        Some("png") => "image/png",
        Some("jpg") | Some("jpeg") => "image/jpeg",
        Some("mml") | Some("xml") => "application/xml",
        Some("docx") => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        Some("pptx") => "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        _ => "application/octet-stream",
    }
}

/// Describe one opened file for the `openFile` bridge answer. The bytes are
/// base64-encoded so binary and text files use the same shape.
pub fn file_entry_json(path: &Path, bytes: &[u8]) -> Value {
    use base64::Engine as _;
    let name = path.file_name().and_then(|value| value.to_str()).unwrap_or("file").to_string();
    json!({
        "name": name,
        "path": path.to_string_lossy(),
        "size": bytes.len(),
        "mime": mime_for_path(path),
        "encoding": "base64",
        "data": base64::engine::general_purpose::STANDARD.encode(bytes),
    })
}

/// Build the script injected into every window before the page runs. It
/// defines `window.formularlyDesktop` and the resolver the host calls with an
/// answer.
pub fn bridge_script(base_url: &str, platform: &str, version: &str) -> String {
    let base_literal = serde_json::to_string(base_url).unwrap_or_else(|_| "\"\"".to_string());
    let platform_literal = serde_json::to_string(platform).unwrap_or_else(|_| "\"linux\"".to_string());
    let version_literal = serde_json::to_string(version).unwrap_or_else(|_| "\"\"".to_string());
    format!(
        r#"(function () {{
  if (window.formularlyDesktop) return;
  const pending = new Map();
  let nextId = 1;
  function invoke(action, params) {{
    return new Promise(function (resolve) {{
      const id = String(nextId++);
      pending.set(id, resolve);
      try {{
        window.ipc.postMessage(JSON.stringify({{ id: id, action: action, params: params || {{}} }}));
      }} catch (error) {{
        pending.delete(id);
        resolve({{ ok: false, error: String((error && error.message) || error) }});
      }}
    }});
  }}
  window.__formularlyNativeResolve = function (id, payload) {{
    const key = String(id);
    const resolve = pending.get(key);
    if (!resolve) return;
    pending.delete(key);
    let value;
    try {{ value = typeof payload === 'string' ? JSON.parse(payload) : payload; }}
    catch (error) {{ value = {{ ok: false, error: 'Invalid native response' }}; }}
    resolve(value);
  }};
  const desktop = {{
    isNative: true,
    version: {version_literal},
    platform: {platform_literal},
    baseUrl: {base_literal},
    info: function () {{ return invoke('info', {{}}); }},
    saveFile: function (params) {{ return invoke('saveFile', params || {{}}); }},
    openFile: function (params) {{ return invoke('openFile', params || {{}}); }},
    print: function () {{ return invoke('print', {{}}); }},
    exit: function () {{ return invoke('exit', {{}}); }},
    openWindow: function (params) {{ return invoke('openWindow', typeof params === 'string' ? {{ url: params }} : (params || {{}})); }},
    setTitle: function (title) {{ return invoke('setTitle', typeof title === 'string' ? {{ title: title }} : (title || {{}})); }},
    closeWindow: function () {{ return invoke('closeWindow', {{}}); }},
    openExternal: function (url) {{ return invoke('openExternal', typeof url === 'string' ? {{ url: url }} : (url || {{}})); }},
  }};
  Object.defineProperty(window, 'formularlyDesktop', {{ value: desktop, enumerable: true, configurable: false, writable: false }});
}})();"#
    )
}

/// The script that hands a JSON answer back to the bridge promise. The
/// response text is encoded as a JavaScript string literal so no content can
/// escape into the script.
pub fn resolve_script(id: &str, response: &Value) -> String {
    let payload = serde_json::to_string(response).unwrap_or_else(|_| "{\"ok\":false,\"error\":\"Invalid response\"}".to_string());
    let id_literal = serde_json::to_string(id).unwrap_or_else(|_| "\"\"".to_string());
    let payload_literal = serde_json::to_string(&payload).unwrap_or_else(|_| "\"\"".to_string());
    format!("window.__formularlyNativeResolve && window.__formularlyNativeResolve({id_literal}, {payload_literal});")
}

/// Error answer helper.
pub fn error_response(message: impl Into<String>) -> Value {
    json!({ "ok": false, "error": message.into() })
}

/// Cancel answer helper.
pub fn canceled_response() -> Value {
    json!({ "ok": false, "canceled": true })
}

/// The command line used for an external link in the system browser. This is
/// only for links the user chooses to open outside Formularly.
pub fn external_browser_command(platform: &str, url: &str) -> Vec<String> {
    match platform {
        "windows" => vec!["cmd".into(), "/C".into(), "start".into(), "".into(), url.into()],
        "macos" => vec!["open".into(), url.into()],
        _ => vec!["xdg-open".into(), url.into()],
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_bridge_messages() {
        let parsed = parse_bridge_message(r#"{"id":"7","action":"saveFile","params":{"suggestedName":"a.eqe"}}"#).unwrap();
        assert_eq!(parsed.id, "7");
        assert_eq!(parsed.action, "saveFile");
        assert_eq!(parsed.param_str("suggestedName"), Some("a.eqe"));
        let numeric = parse_bridge_message(r#"{"id":12,"action":"info"}"#).unwrap();
        assert_eq!(numeric.id, "12");
        assert_eq!(numeric.params, json!({}));
        assert!(parse_bridge_message("not json").unwrap_err().contains("not valid JSON"));
        assert!(parse_bridge_message(r#"{"action":"info"}"#).unwrap_err().contains("no id"));
        assert!(parse_bridge_message(r#"{"id":"1"}"#).unwrap_err().contains("no action"));
        assert!(parse_bridge_message(r#"{"id":"1","action":"info","params":[]}"#).unwrap_err().contains("object"));
    }

    #[test]
    fn resolves_local_window_addresses() {
        let base = "http://127.0.0.1:8123/";
        assert_eq!(resolve_window_url(base, None).unwrap(), "http://127.0.0.1:8123/");
        assert_eq!(
            resolve_window_url(base, Some("#open=fq1.abc.def")).unwrap(),
            "http://127.0.0.1:8123/#open=fq1.abc.def"
        );
        assert_eq!(
            resolve_window_url(base, Some("index.html?focus=calculator")).unwrap(),
            "http://127.0.0.1:8123/index.html?focus=calculator"
        );
        assert_eq!(
            resolve_window_url("http://127.0.0.1:8123/app/", Some("../other")).unwrap(),
            "http://127.0.0.1:8123/other"
        );
        assert_eq!(
            resolve_window_url(base, Some("https://localhost:8443/#open=fq1.x.y")).unwrap(),
            "https://localhost:8443/#open=fq1.x.y"
        );
        assert!(resolve_window_url(base, Some("https://example.com/")).unwrap_err().contains("Only local"));
        assert!(resolve_window_url(base, Some("file:///etc/passwd")).unwrap_err().contains("Only local"));
        assert!(resolve_window_url(base, Some("javascript:alert(1)")).unwrap_err().contains("Only local"));
        assert!(resolve_window_url(base, Some("formularly://open?token=fq1.a.b")).unwrap_err().contains("Formularly links"));
        assert!(resolve_window_url(base, Some("http://user:pass@127.0.0.1:8123/")).is_err());
        assert!(!is_allowed_app_url(&Url::parse("http://192.168.1.5:8123/").unwrap(), "https://example.com/"));
        assert!(is_allowed_app_url(&Url::parse("http://192.168.1.5:8000/x").unwrap(), "http://192.168.1.5:8000/"));
        assert!(is_allowed_app_url(&Url::parse("http://[::1]:8123/").unwrap(), base));
        assert!(is_allowed_app_url(&Url::parse("http://localhost:9000/").unwrap(), base));
    }

    #[test]
    fn identifies_external_links() {
        let base = "http://127.0.0.1:8123/";
        assert!(is_external_http_url("https://github.com/formularly/formularly", base));
        assert!(!is_external_http_url("http://127.0.0.1:8123/#open=x", base));
        assert!(!is_external_http_url("mailto:someone@example.com", base));
        assert_eq!(external_http_url("https://example.com/a b").unwrap(), "https://example.com/a%20b");
        assert!(external_http_url("javascript:alert(1)").is_err());
        assert_eq!(external_browser_command("linux", "https://example.com/"), vec!["xdg-open", "https://example.com/"]);
        assert_eq!(external_browser_command("macos", "https://example.com/"), vec!["open", "https://example.com/"]);
        assert_eq!(
            external_browser_command("windows", "https://example.com/"),
            vec!["cmd", "/C", "start", "", "https://example.com/"]
        );
    }

    #[test]
    fn cleans_suggested_names() {
        assert_eq!(sanitize_file_name("My Equation.eqe"), "My Equation.eqe");
        assert_eq!(sanitize_file_name("../../etc/passwd"), "_.._etc_passwd");
        assert_eq!(sanitize_file_name("a\u{0007}b\nc"), "a_b_c");
        assert_eq!(sanitize_file_name("  .hidden. "), "hidden");
        assert_eq!(sanitize_file_name("   "), "equation.eqe");
        assert_eq!(sanitize_file_name("x".repeat(400).as_str()).len(), 180);
    }

    #[test]
    fn parses_dialog_filters_and_file_data() {
        let filters = parse_filters(Some(&json!([
            {"name": "Formularly equation", "extensions": [".eqe", "json", "bad/ext", ""]},
            {"name": "", "extensions": []},
            {"name": "Text", "extensions": ["TXT"]}
        ])));
        assert_eq!(
            filters,
            vec![
                ("Formularly equation".to_string(), vec!["eqe".to_string(), "json".to_string()]),
                ("Text".to_string(), vec!["txt".to_string()])
            ]
        );
        assert!(parse_filters(None).is_empty());
        assert_eq!(decode_file_data(Some(&json!("x^2")), None).unwrap(), b"x^2");
        assert_eq!(decode_file_data(Some(&json!("eF4y")), Some("base64")).unwrap(), b"x^2");
        assert!(decode_file_data(Some(&json!("***")), Some("base64")).unwrap_err().contains("base64"));
        assert!(decode_file_data(None, None).unwrap_err().contains("no file data"));
        assert!(decode_file_data(Some(&json!("x")), Some("hex")).unwrap_err().contains("Unsupported"));
    }

    #[test]
    fn describes_opened_files() {
        let entry = file_entry_json(Path::new("/tmp/My Equation.eqe"), b"{}");
        assert_eq!(entry["name"], json!("My Equation.eqe"));
        assert_eq!(entry["size"], json!(2));
        assert_eq!(entry["mime"], json!("application/json"));
        assert_eq!(entry["encoding"], json!("base64"));
        assert_eq!(entry["data"], json!("e30="));
        assert_eq!(mime_for_path(Path::new("diagram.svg")), "image/svg+xml");
        assert_eq!(mime_for_path(Path::new("unknown.bin")), "application/octet-stream");
    }

    #[test]
    fn builds_the_injected_bridge_script() {
        let script = bridge_script("http://127.0.0.1:8123/", "linux", "0.4.1.0");
        assert!(script.contains("window.formularlyDesktop"));
        assert!(script.contains("__formularlyNativeResolve"));
        assert!(script.contains("\"http://127.0.0.1:8123/\""));
        assert!(script.contains("\"linux\""));
        assert!(script.contains("\"0.4.1.0\""));
        assert!(script.contains("openWindow"));
        assert!(script.contains("saveFile"));
        assert!(script.contains("openFile"));
        assert!(script.contains("print"));
        assert!(script.contains("exit"));
        let quoted = bridge_script("http://127.0.0.1:8123/\"quoted\"", "linux", "0.4.1.0");
        assert!(quoted.contains("8123/\\\"quoted\\\""));
    }

    #[test]
    fn encodes_responses_safely() {
        let script = resolve_script("a\"b", &json!({"ok": true, "text": "line1\nline2 \"quoted\" \\ </script>"}));
        assert!(script.starts_with("window.__formularlyNativeResolve"));
        assert!(script.contains("\"a\\\"b\""));
        assert!(!script.contains("\n"));
        assert!(script.contains("line1"));
        assert!(script.contains("line2"));
        let parsed: serde_json::Value = serde_json::from_str(&serde_json::to_string(&"{\"ok\":true}").unwrap()).unwrap();
        assert_eq!(parsed, json!("{\"ok\":true}"));
    }
}
