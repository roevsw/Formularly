//! Local automation endpoints for the Office macros on macOS.
//!
//! Word and PowerPoint for Mac have no third-party OLE server. The generated
//! VBA templates and AppleScript hooks talk to these endpoints instead: they
//! render one equation into SVG/PNG pictures plus a `customXml` part, recover
//! the payload of a selected picture, and stage an equation for insertion.
//!
//! The wire format is the same line-oriented manifest the development toolkit
//! uses (`formularly-word/1`, one `key=value` per line, UTF-8), so the VBA
//! manifest parser works unchanged. Requesting JSON returns the same fields as
//! a JSON object.

use crate::engine::{Engine, DEFAULT_COLOR, DEFAULT_DPI, DEFAULT_FONT_PT};
use crate::payload::{
    build_equation_with_identity, canonical_json, sha256_hex, xml_escape_attr, xml_escape_text,
    BuiltEquation, EquationIdentity, EquationRequest,
};
use formularly_core::PRODUCT_VERSION;
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const PROTOCOL: &str = "formularly-word/1";
pub const ACTIONS: [&str; 6] = ["health", "prepare", "resolve-selection", "to-omml", "stage", "take"];
pub const PREPARE_ACTIONS: [&str; 3] = ["insert-inline", "insert-display", "insert-numbered"];
pub const LEGACY_STORE_NS: &str = "urn:openmath:eq:1";
pub const META_NS_PREFIX: &str = "urn:eqe:equation:v1:";
pub const SCHEMA_URI: &str = "eqe.equation/1";
pub const PAYLOAD_FORMAT: &str = "formularly-equation/1";

/// Serialise a field object as the line-oriented manifest.
pub fn manifest_encode(header: &str, fields: &Value) -> String {
    let mut out = String::from(header);
    out.push('\n');
    if let Some(map) = fields.as_object() {
        for (key, value) in map {
            let text = match value {
                Value::Null => continue,
                Value::Bool(flag) => (if *flag { "1" } else { "0" }).to_string(),
                Value::Number(number) => number.to_string(),
                Value::String(text) => one_line(text),
                other => one_line(&other.to_string()),
            };
            out.push_str(key);
            out.push('=');
            out.push_str(&text);
            out.push('\n');
        }
    }
    out
}

fn one_line(text: &str) -> String {
    text.replace("\r\n", " ").replace(['\r', '\n'], " ").trim().to_string()
}

pub fn error_fields(action: &str, message: &str) -> Value {
    json!({"ok": false, "action": action, "error": one_line(message)})
}

fn unique_suffix() -> String {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let seed = format!("{}:{}:{}", now.as_nanos(), std::process::id(), now.subsec_nanos());
    sha256_hex(seed.as_bytes())[..12].to_string()
}

fn session_dir(root: &Path, prefix: &str) -> Result<PathBuf, String> {
    let name = format!("{prefix}-{}", unique_suffix());
    let dir = root.join(name);
    std::fs::create_dir_all(&dir).map_err(|error| format!("cannot create the request folder: {error}"))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700));
    }
    Ok(dir)
}

fn write_file(dir: &Path, name: &str, data: &[u8]) -> Result<String, String> {
    let target = dir.join(name);
    std::fs::write(&target, data).map_err(|error| format!("cannot write {}: {error}", target.display()))?;
    Ok(std::fs::canonicalize(&target)
        .unwrap_or(target)
        .to_string_lossy()
        .to_string())
}

fn string_field<'a>(value: &'a Value, key: &str) -> Option<&'a str> {
    value.get(key).and_then(Value::as_str)
}

fn parse_payload_value(value: &Value) -> Result<Value, String> {
    match value {
        Value::Object(_) => Ok(value.clone()),
        Value::String(text) => serde_json::from_str::<Value>(text)
            .map_err(|error| format!("the payload is not valid JSON: {error}"))
            .and_then(|parsed| {
                if parsed.is_object() {
                    Ok(parsed)
                } else {
                    Err("the payload must be a JSON object".to_string())
                }
            }),
        _ => Err("a payload is required".to_string()),
    }
}

fn title_and_description(payload: &Value) -> (String, String) {
    let metadata = payload.get("metadata").and_then(Value::as_object);
    let extra = payload.get("extra").and_then(Value::as_object);
    let pick = |keys: &[&str]| -> String {
        for key in keys {
            if let Some(text) = metadata.and_then(|m| m.get(*key)).and_then(Value::as_str) {
                if !text.trim().is_empty() {
                    return text.to_string();
                }
            }
            if let Some(text) = extra.and_then(|m| m.get(*key)).and_then(Value::as_str) {
                if !text.trim().is_empty() {
                    return text.to_string();
                }
            }
        }
        String::new()
    };
    let title = pick(&["title"]);
    let description = pick(&["description", "alt"]);
    (title, description)
}

fn readable_alt(payload: &Value, max_length: usize) -> String {
    let (title, description) = title_and_description(payload);
    let candidates = [
        payload.get("metadata").and_then(|m| m.get("alt")).and_then(Value::as_str),
        if description.is_empty() { None } else { Some(description.as_str()) },
        if title.is_empty() { None } else { Some(title.as_str()) },
        payload.get("latex").and_then(Value::as_str),
    ];
    let readable = candidates
        .into_iter()
        .flatten()
        .map(str::trim)
        .find(|text| !text.is_empty())
        .unwrap_or("Formularly equation");
    let cleaned: String = readable.split_whitespace().collect::<Vec<_>>().join(" ");
    let room = max_length.saturating_sub(1).max(1);
    if cleaned.chars().count() > room {
        let mut short: String = cleaned.chars().take(room.saturating_sub(1)).collect();
        short.push('\u{2026}');
        short
    } else {
        cleaned
    }
}

fn alt_text_for(payload: &Value, eq_id: &str, rev: u64) -> String {
    let suffix = format!(" [eqe:v1:{eq_id}#r{rev}]");
    let room = 220usize.saturating_sub(suffix.len()).max(24);
    format!("{}{}", readable_alt(payload, room), suffix)
}

fn meta_xml_for(built: &BuiltEquation, host: &str, display: bool, source: &str) -> String {
    let id = &built.id;
    let rev = built.rev;
    let namespace = format!("{META_NS_PREFIX}{id}");
    let updated = built.payload.get("updated").and_then(Value::as_str).unwrap_or("");
    let created = built.payload.get("created").and_then(Value::as_str).unwrap_or("");
    let sha = built
        .payload
        .get("hashes")
        .and_then(|h| h.get("payload"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let ast_json = canonical_json(&built.ast);
    let latex = built.payload.get("latex").and_then(Value::as_str).unwrap_or("");
    let mut xml = String::new();
    xml.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>");
    xml.push_str(&format!(
        "<eqe:equation xmlns:eqe=\"{}\" id=\"{}\" rev=\"{}\" schema=\"{}\" host=\"{}\" display=\"{}\" source=\"{}\" origin=\"{}\" created=\"{}\" updatedAt=\"{}\">",
        xml_escape_attr(&namespace),
        xml_escape_attr(id),
        rev,
        SCHEMA_URI,
        xml_escape_attr(host),
        if display { "true" } else { "false" },
        xml_escape_attr(source),
        xml_escape_attr(source),
        xml_escape_attr(created),
        xml_escape_attr(updated),
    ));
    xml.push_str(&format!("<eqe:ast format=\"eqe-json/1\">{}</eqe:ast>", xml_escape_text(&ast_json)));
    xml.push_str(&format!("<eqe:latex>{}</eqe:latex>", xml_escape_text(latex)));
    xml.push_str(&format!("<eqe:sha256>{}</eqe:sha256>", xml_escape_text(sha)));
    xml.push_str(&format!(
        "<eqe:payload format=\"{PAYLOAD_FORMAT}\">{}</eqe:payload>",
        xml_escape_text(&built.payload_json)
    ));
    xml.push_str("</eqe:equation>");
    xml
}

fn geometry_fields(render: &Value, display: bool, out: &mut Map<String, Value>) {
    let number = |key: &str| render.get(key).and_then(Value::as_f64);
    if let Some(width) = number("width_pt") {
        out.insert("width_pt".into(), json!(width));
    }
    if let Some(height) = number("height_pt") {
        out.insert("height_pt".into(), json!(height));
    }
    if let Some(depth) = number("depth_pt") {
        out.insert("baseline_pt".into(), json!(depth));
    }
    if let Some(emu) = render.get("width_emu").and_then(Value::as_i64) {
        out.insert("width_emu".into(), json!(emu));
    }
    if let Some(emu) = render.get("height_emu").and_then(Value::as_i64) {
        out.insert("height_emu".into(), json!(emu));
    }
    let position = if display {
        0
    } else {
        render
            .get("baseline_half_points")
            .and_then(Value::as_i64)
            .unwrap_or(0)
    };
    out.insert("position_half_points".into(), json!(position));
}

/// `POST /api/automation/prepare`: render one equation and write the files a
/// Word or PowerPoint host inserts.
pub fn prepare(engine: &Engine, root: &Path, body: &Value) -> Result<Value, String> {
    let action = string_field(body, "action").unwrap_or("");
    if !PREPARE_ACTIONS.contains(&action) {
        return Err(format!("unsupported prepare action: {action:?}"));
    }
    let payload_value = body.get("payload").ok_or_else(|| "a payload is required".to_string())?;
    let payload = parse_payload_value(payload_value)?;
    let options = body.get("options").and_then(Value::as_object);
    let host = options
        .and_then(|o| o.get("host"))
        .and_then(Value::as_str)
        .or_else(|| string_field(body, "host"))
        .unwrap_or("word")
        .to_string();
    let display = action != "insert-inline";
    let numbered = options
        .and_then(|o| o.get("numbered"))
        .and_then(Value::as_bool)
        .unwrap_or(action == "insert-numbered");
    let style = payload.get("style").and_then(Value::as_object);
    let render = payload.get("render").and_then(Value::as_object);
    let font_size = options
        .and_then(|o| o.get("font_size_pt"))
        .and_then(Value::as_f64)
        .or_else(|| style.and_then(|s| s.get("size_pt")).and_then(Value::as_f64))
        .or_else(|| style.and_then(|s| s.get("fontSize")).and_then(Value::as_f64))
        .or_else(|| render.and_then(|r| r.get("font_size_pt")).and_then(Value::as_f64))
        .unwrap_or(DEFAULT_FONT_PT)
        .clamp(1.0, 400.0);
    let color = options
        .and_then(|o| o.get("color"))
        .and_then(Value::as_str)
        .map(str::to_string)
        .or_else(|| style.and_then(|s| s.get("color")).and_then(Value::as_str).map(str::to_string))
        .or_else(|| render.and_then(|r| r.get("color")).and_then(Value::as_str).map(str::to_string))
        .unwrap_or_else(|| DEFAULT_COLOR.to_string());
    let dpi = options
        .and_then(|o| o.get("dpi"))
        .and_then(Value::as_u64)
        .or_else(|| render.and_then(|r| r.get("dpi")).and_then(Value::as_u64))
        .unwrap_or(DEFAULT_DPI as u64) as u32;
    let (title, description) = title_and_description(&payload);
    let ast = payload.get("ast").filter(|value| value.is_object()).cloned();
    let latex = payload.get("latex").and_then(Value::as_str).map(str::to_string);
    if ast.is_none() && latex.as_deref().map(str::trim).unwrap_or("").is_empty() {
        return Err("the payload needs an ast or latex".to_string());
    }
    let source = string_field(&payload, "source").unwrap_or(&host).to_string();
    let identity = EquationIdentity {
        id: string_field(&payload, "id").map(str::to_string),
        rev: payload.get("rev").and_then(Value::as_u64).map(|value| value as u32),
        created: string_field(&payload, "created").map(str::to_string),
        updated: string_field(&payload, "updated").map(str::to_string),
        source: Some(source.clone()),
        number_value: payload
            .get("numbering")
            .and_then(|n| n.get("value"))
            .and_then(Value::as_i64),
    };
    let request = EquationRequest {
        latex,
        ast,
        title,
        description,
        numbered,
        inline: !display,
        source: source.clone(),
    };
    let built = build_equation_with_identity(engine, &request, font_size, dpi, &color, &identity)
        .map_err(|error| error.message)?;
    let meta_xml = meta_xml_for(&built, &host, display, &source);
    let alt = alt_text_for(&built.payload, &built.id, built.rev as u64);
    let dir = session_dir(root, action)?;
    let svg_path = if built.svg.is_empty() {
        String::new()
    } else {
        write_file(&dir, "equation.svg", built.svg.as_bytes())?
    };
    let png_path = if built.png.is_empty() {
        String::new()
    } else {
        write_file(&dir, "equation.png", &built.png)?
    };
    let meta_path = write_file(&dir, "meta.xml", meta_xml.as_bytes())?;
    let payload_path = write_file(&dir, "payload.json", built.payload_json.as_bytes())?;
    let session_path = std::fs::canonicalize(&dir).unwrap_or(dir).to_string_lossy().to_string();
    let mut out = Map::new();
    out.insert("ok".into(), json!(true));
    out.insert("action".into(), json!(action));
    out.insert("id".into(), json!(built.id));
    out.insert("rev".into(), json!(built.rev));
    out.insert("inline".into(), json!(!display));
    out.insert("display".into(), json!(display));
    out.insert("numbered".into(), json!(numbered));
    out.insert("alt_text".into(), json!(alt));
    out.insert("meta_xml".into(), json!(meta_path));
    if !svg_path.is_empty() {
        out.insert("svg".into(), json!(svg_path));
    }
    if !png_path.is_empty() {
        out.insert("png".into(), json!(png_path));
    }
    out.insert("payload_json".into(), json!(payload_path));
    out.insert("session_dir".into(), json!(session_path));
    out.insert("width_pt".into(), json!(built.metrics.width_pt));
    out.insert("height_pt".into(), json!(built.metrics.height_pt));
    out.insert("baseline_pt".into(), json!(built.metrics.descent_pt));
    geometry_fields(&built.render, display, &mut out);
    Ok(Value::Object(out))
}

fn unescape_xml(text: &str) -> String {
    text.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&apos;", "'")
        .replace("&amp;", "&")
}

fn between<'a>(text: &'a str, start: &str, end: &str) -> Option<&'a str> {
    let begin = text.find(start)? + start.len();
    let tail = &text[begin..];
    let finish = tail.find(end)?;
    Some(&tail[..finish])
}

fn tag_text(text: &str, tag: &str) -> Option<String> {
    let open_prefix = format!("<{tag}");
    let close = format!("</{tag}>");
    let open = text.find(&open_prefix)?;
    let after_open = &text[open..];
    let body_start = after_open.find('>')? + 1;
    let body = &after_open[body_start..];
    let body_end = body.find(&close)?;
    Some(unescape_xml(&body[..body_end]))
}

fn parse_payload_from_meta(xml: &str, eq_id: Option<&str>) -> Option<Value> {
    if let Some(raw) = tag_text(xml, "eqe:payload") {
        if let Ok(value) = serde_json::from_str::<Value>(raw.trim()) {
            if value.is_object() {
                return Some(value);
            }
        }
    }
    let ast_text = tag_text(xml, "eqe:ast")?;
    let ast: Value = serde_json::from_str(ast_text.trim()).ok()?;
    if !ast.is_object() {
        return None;
    }
    let id = eq_id
        .map(str::to_string)
        .or_else(|| between(xml, " id=\"", "\"").map(str::to_string))?;
    let rev = between(xml, " rev=\"", "\"")
        .and_then(|value| value.parse::<u64>().ok())
        .unwrap_or(1);
    let display = between(xml, " display=\"", "\"").map(|value| value == "true").unwrap_or(false);
    let latex = tag_text(xml, "eqe:latex").unwrap_or_default();
    let source = between(xml, " source=\"", "\"").unwrap_or("editor");
    Some(json!({
        "format": "formularly-equation",
        "version": 1,
        "id": id,
        "rev": rev,
        "kind": if display { "display" } else { "inline" },
        "source": source,
        "ast": ast,
        "latex": latex,
        "sha256": "",
    }))
}

fn parse_id_from_alt(text: &str) -> Option<(String, Option<u64>)> {
    for prefix in ["eqe:v1:", "meq:", "formularly:eq:", "formularly://equation/"] {
        if let Some(index) = text.find(prefix) {
            let rest = &text[index + prefix.len()..];
            let id: String = rest
                .chars()
                .take_while(|ch| ch.is_ascii_alphanumeric() || matches!(ch, '_' | '.' | ':' | '-'))
                .collect();
            if id.is_empty() {
                continue;
            }
            let rev = rest
                .find("#r")
                .and_then(|pos| rest[pos + 2..].chars().take_while(|ch| ch.is_ascii_digit()).collect::<String>().parse::<u64>().ok());
            return Some((id, rev));
        }
    }
    None
}

fn payload_from_flat_opc_media(xml: &str) -> Option<Value> {
    use base64::Engine as _;
    let mut rest = xml;
    while let Some(start) = rest.find("<pkg:binaryData") {
        let after = &rest[start..];
        let body_start = match after.find('>') {
            Some(index) => index + 1,
            None => return None,
        };
        let tail = &after[body_start..];
        let body_end = match tail.find("</pkg:binaryData>") {
            Some(index) => index,
            None => return None,
        };
        let raw: String = tail[..body_end].split_whitespace().collect();
        if let Ok(bytes) = base64::engine::general_purpose::STANDARD.decode(raw.as_bytes()) {
            let found: Option<Vec<u8>> = if bytes.starts_with(&[0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a]) {
                formularly_ooxml::clipboard::extract_png_payload(&bytes, None)
            } else if bytes.starts_with(b"<svg") || bytes.windows(4).any(|window| window == b"<svg") {
                formularly_ooxml::clipboard::extract_svg_payload(&bytes, "metadata")
            } else {
                None
            };
            if let Some(found) = found {
                if let Ok(value) = serde_json::from_slice::<Value>(&found) {
                    if value.is_object() {
                        return Some(value);
                    }
                }
            }
        }
        rest = &tail[body_end + "</pkg:binaryData>".len()..];
    }
    None
}

fn read_body_text(body: &Value, value_key: &str, path_key: &str) -> String {
    if let Some(text) = string_field(body, value_key) {
        if !text.is_empty() {
            return text.to_string();
        }
    }
    if let Some(path) = string_field(body, path_key) {
        if !path.is_empty() {
            if let Ok(text) = std::fs::read_to_string(path) {
                return text;
            }
        }
    }
    String::new()
}

fn resolve_payload_fields(root: &Path, action: &str, payload: &Value, custom_xml: Option<&str>) -> Result<Value, String> {
    let eq_id = string_field(payload, "id")
        .map(str::to_string)
        .filter(|id| !id.is_empty())
        .ok_or_else(|| "the payload has no equation id".to_string())?;
    let rev = payload.get("rev").and_then(Value::as_u64).unwrap_or(1);
    let kind = string_field(payload, "kind").unwrap_or("inline");
    let display = kind == "display";
    let payload_json = canonical_json(payload);
    let alt = alt_text_for(payload, &eq_id, rev);
    let meta_xml = match custom_xml {
        Some(xml) if xml.contains("<eqe:equation") || xml.contains("<equations") => xml.to_string(),
        _ => {
            let namespace = format!("{META_NS_PREFIX}{eq_id}");
            let ast_json = payload.get("ast").map(canonical_json).unwrap_or_else(|| "{}".to_string());
            let latex = payload.get("latex").and_then(Value::as_str).unwrap_or("");
            let source = string_field(payload, "source").unwrap_or("editor");
            let updated = string_field(payload, "updated").unwrap_or("");
            format!(
                "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?><eqe:equation xmlns:eqe=\"{}\" id=\"{}\" rev=\"{}\" schema=\"{}\" host=\"{}\" display=\"{}\" source=\"{}\" origin=\"{}\" updatedAt=\"{}\"><eqe:ast format=\"eqe-json/1\">{}</eqe:ast><eqe:latex>{}</eqe:latex><eqe:payload format=\"{}\">{}</eqe:payload></eqe:equation>",
                xml_escape_attr(&namespace),
                xml_escape_attr(&eq_id),
                rev,
                SCHEMA_URI,
                xml_escape_attr(source),
                if display { "true" } else { "false" },
                xml_escape_attr(source),
                xml_escape_attr(source),
                xml_escape_attr(updated),
                xml_escape_text(&ast_json),
                xml_escape_text(latex),
                PAYLOAD_FORMAT,
                xml_escape_text(&payload_json),
            )
        }
    };
    let dir = session_dir(root, &format!("{action}-read"))?;
    let meta_path = write_file(&dir, "meta.xml", meta_xml.as_bytes())?;
    let payload_path = write_file(&dir, "payload.json", payload_json.as_bytes())?;
    let session_path = std::fs::canonicalize(&dir).unwrap_or(dir).to_string_lossy().to_string();
    let mut out = Map::new();
    out.insert("ok".into(), json!(true));
    out.insert("action".into(), json!(action));
    out.insert("id".into(), json!(eq_id));
    out.insert("rev".into(), json!(rev));
    out.insert("inline".into(), json!(!display));
    out.insert("display".into(), json!(display));
    out.insert("kind".into(), json!(kind));
    out.insert("alt_text".into(), json!(alt));
    out.insert("meta_xml".into(), json!(meta_path));
    out.insert("payload_json".into(), json!(payload_path));
    out.insert("session_dir".into(), json!(session_path));
    if let Some(render) = payload.get("render").filter(|value| value.is_object()) {
        geometry_fields(render, display, &mut out);
    }
    Ok(Value::Object(out))
}

/// `POST /api/automation/resolve-selection`: recover the payload of a selected
/// picture from its `customXml` part, alternative text or embedded payload.
pub fn resolve_selection(root: &Path, body: &Value) -> Result<Value, String> {
    let alt_text = read_body_text(body, "alt_text", "alt_text_path");
    let custom_xml = read_body_text(body, "custom_xml", "custom_xml_path");
    let word_openxml = read_body_text(body, "word_openxml", "word_openxml_path");
    let mut eq_id = string_field(body, "eq_id").map(str::to_string).filter(|id| !id.is_empty());
    let mut parsed_rev = None;
    if let Some((id, rev)) = parse_id_from_alt(&alt_text) {
        if eq_id.is_none() {
            eq_id = Some(id);
        }
        parsed_rev = rev;
    }
    let mut payload: Option<Value> = None;
    if let Some(value) = body.get("payload") {
        if value.is_object() {
            payload = Some(value.clone());
        } else if let Some(text) = value.as_str() {
            payload = serde_json::from_str::<Value>(text).ok().filter(Value::is_object);
        }
    }
    if payload.is_none() && !custom_xml.trim().is_empty() {
        payload = parse_payload_from_meta(&custom_xml, eq_id.as_deref());
    }
    if payload.is_none() && !word_openxml.trim().is_empty() {
        if word_openxml.contains("<eqe:payload") {
            payload = parse_payload_from_meta(&word_openxml, eq_id.as_deref());
        }
        if payload.is_none() {
            payload = payload_from_flat_opc_media(&word_openxml);
        }
    }
    let payload = payload.ok_or_else(|| {
        "the selection carries no Formularly payload (customXml part, picture metadata or payload token)".to_string()
    })?;
    let mut payload = payload;
    if let Some(id) = &eq_id {
        if let Some(map) = payload.as_object_mut() {
            map.entry("id".to_string()).or_insert_with(|| json!(id));
        }
    }
    if let Some(rev) = parsed_rev {
        if let Some(map) = payload.as_object_mut() {
            if map.get("rev").and_then(Value::as_u64).is_none() {
                map.insert("rev".to_string(), json!(rev));
            }
        }
    }
    resolve_payload_fields(root, "resolve-selection", &payload, if custom_xml.trim().is_empty() { None } else { Some(&custom_xml) })
}

fn safe_part(value: &str) -> String {
    let cleaned: String = value
        .chars()
        .map(|ch| if ch.is_ascii_alphanumeric() || matches!(ch, '_' | '-' | '.') { ch } else { '_' })
        .collect();
    let trimmed = cleaned.trim_matches(['.', '_']);
    if trimmed.is_empty() { "default".to_string() } else { trimmed.to_string() }
}

fn stage_path(root: &Path, host: &str, slot: &str) -> Result<PathBuf, String> {
    let dir = root.join("staged");
    std::fs::create_dir_all(&dir).map_err(|error| format!("cannot create the staging folder: {error}"))?;
    Ok(dir.join(format!("{}__{}.json", safe_part(host), safe_part(slot))))
}

/// `POST /api/automation/stage`: queue an equation for a host slot.
pub fn stage(root: &Path, body: &Value) -> Result<Value, String> {
    let payload_value = body.get("payload").ok_or_else(|| "a payload is required".to_string())?;
    let payload = parse_payload_value(payload_value)?;
    let host = string_field(body, "host").unwrap_or("word");
    let slot = string_field(body, "slot").unwrap_or("default");
    let path = stage_path(root, host, slot)?;
    std::fs::write(&path, canonical_json(&payload)).map_err(|error| format!("cannot stage the equation: {error}"))?;
    Ok(json!({
        "ok": true,
        "action": "stage",
        "id": string_field(&payload, "id").unwrap_or(""),
        "rev": payload.get("rev").and_then(Value::as_u64).unwrap_or(1),
        "slot": safe_part(slot),
        "host": safe_part(host),
    }))
}

/// `POST /api/automation/take`: return and remove a staged equation.
pub fn take(root: &Path, body: &Value) -> Result<Value, String> {
    let host = string_field(body, "host").unwrap_or("word");
    let slot = string_field(body, "slot").unwrap_or("default");
    let path = stage_path(root, host, slot)?;
    let text = std::fs::read_to_string(&path)
        .map_err(|_| format!("no staged equation for {}/{}", safe_part(host), safe_part(slot)))?;
    let _ = std::fs::remove_file(&path);
    let payload: Value = serde_json::from_str(&text).map_err(|error| format!("the staged equation is damaged: {error}"))?;
    if !payload.is_object() {
        return Err("the staged equation is damaged: not a JSON object".to_string());
    }
    let mut fields = resolve_payload_fields(root, "take", &payload, None)?;
    if let Some(map) = fields.as_object_mut() {
        map.insert("action".into(), json!("take"));
    }
    Ok(fields)
}

/// `GET /api/automation/health` and the JSON health object.
pub fn health_fields() -> Value {
    json!({
        "ok": true,
        "protocol": PROTOCOL,
        "service": "formularly-word-automation",
        "version": PRODUCT_VERSION,
        "actions": ACTIONS,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manifest_is_line_oriented() {
        let fields = json!({"ok": true, "id": "eq_1", "alt_text": "two\nlines"});
        let text = manifest_encode(PROTOCOL, &fields);
        assert!(text.starts_with("formularly-word/1\n"));
        assert!(text.contains("ok=1\n"));
        assert!(text.contains("alt_text=two lines\n"));
    }

    #[test]
    fn meta_xml_payload_round_trips() {
        let payload = json!({
            "format": "formularly-equation",
            "version": 1,
            "id": "eq_0123456789AB",
            "rev": 3,
            "kind": "display",
            "ast": {"type": "math", "children": []},
            "latex": "x^2",
            "source": "word"
        });
        let xml = format!(
            "<eqe:equation xmlns:eqe=\"urn:eqe:equation:v1:eq_0123456789AB\" id=\"eq_0123456789AB\" rev=\"3\" display=\"true\"><eqe:payload format=\"formularly-equation/1\">{}</eqe:payload></eqe:equation>",
            xml_escape_text(&canonical_json(&payload))
        );
        let parsed = parse_payload_from_meta(&xml, None).expect("payload parsed");
        assert_eq!(parsed["id"], "eq_0123456789AB");
        assert_eq!(parsed["latex"], "x^2");
        assert_eq!(parsed["ast"]["type"], "math");
    }

    #[test]
    fn alt_text_ids_are_recognised() {
        let (id, rev) = parse_id_from_alt("x squared [eqe:v1:eq_0123456789AB#r4]").unwrap();
        assert_eq!(id, "eq_0123456789AB");
        assert_eq!(rev, Some(4));
        let (id, rev) = parse_id_from_alt("formularly:eq:eq_0123456789AB").unwrap();
        assert_eq!(id, "eq_0123456789AB");
        assert_eq!(rev, None);
    }
}
