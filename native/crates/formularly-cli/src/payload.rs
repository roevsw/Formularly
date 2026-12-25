//! Own equation payloads: canonical JSON, hashes, picture metadata and ids.
//!
//! Payloads follow the shared `formularly-equation` format (version 1) used by
//! the editor and every native service: canonical JSON, the editor AST, LaTeX,
//! presentation style and a derived render record with four content hashes.

use crate::args::{CliError, CliResult};
use crate::engine::{rasterize_svg, Engine, Metrics, DEFAULT_COLOR, DEFAULT_DPI, DEFAULT_FONT_PT};
use serde_json::{json, Map, Value};

pub use formularly_core::canonical::sha256_hex;
pub use formularly_core::model::new_equation_id;
pub use formularly_core::model::utcnow as utc_now_iso;

/// Payload format marker.
pub const PAYLOAD_FORMAT: &str = "formularly-equation";
/// Payload format version.
pub const PAYLOAD_VERSION: i64 = 1;

/// Allowed payload sources.
pub const SOURCES: [&str; 7] = [
    "editor",
    "word",
    "powerpoint",
    "import",
    "legacy-omml",
    "clipboard",
    "orphan",
];

/// Map a requested source onto the allowed payload vocabulary.
pub fn normalize_source(source: &str) -> &'static str {
    for candidate in SOURCES {
        if candidate == source {
            return candidate;
        }
    }
    "import"
}

/// Deterministic compact JSON with sorted keys.
pub fn canonical_json(value: &Value) -> String {
    formularly_core::canonical_json(value)
        .unwrap_or_else(|_| serde_json::to_string(value).unwrap_or_else(|_| "null".to_string()))
}

/// Format a UTC timestamp as `YYYY-MM-DDTHH:MM:SSZ`.
pub fn format_utc(seconds: i64) -> String {
    let duration = std::time::UNIX_EPOCH + std::time::Duration::from_secs(seconds.max(0) as u64);
    let since = duration
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default();
    let days = (since.as_secs() / 86_400) as i64;
    let rem = since.as_secs() % 86_400;
    let (year, month, day) = civil_from_days(days);
    let hour = rem / 3600;
    let minute = (rem % 3600) / 60;
    let second = rem % 60;
    format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}Z")
}

/// Howard Hinnant's civil-from-days algorithm (days since 1970-01-01).
fn civil_from_days(days: i64) -> (i64, u32, u32) {
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if m <= 2 { y + 1 } else { y };
    (year, m as u32, d as u32)
}

/// Input for one equation to build.
#[derive(Debug, Clone)]
pub struct EquationRequest {
    pub latex: Option<String>,
    pub ast: Option<Value>,
    pub title: String,
    pub description: String,
    pub numbered: bool,
    pub inline: bool,
    pub source: String,
}

impl Default for EquationRequest {
    fn default() -> Self {
        EquationRequest {
            latex: None,
            ast: None,
            title: String::new(),
            description: String::new(),
            numbered: false,
            inline: false,
            source: "editor".to_string(),
        }
    }
}

/// A fully built own equation: AST, LaTeX, payload, pictures and metrics.
#[derive(Debug, Clone)]
pub struct BuiltEquation {
    pub id: String,
    pub rev: u32,
    pub kind: String,
    pub ast: Value,
    pub latex: String,
    pub style: Value,
    pub render: Value,
    pub metrics: Metrics,
    pub payload: Value,
    pub payload_json: String,
    pub svg: String,
    pub png: Vec<u8>,
    pub png_plain: Vec<u8>,
}

/// Resolve the AST and LaTeX of a request through the engine.
pub fn resolve_equation(engine: &Engine, request: &EquationRequest) -> CliResult<(Value, String)> {
    let ast = match (&request.ast, &request.latex) {
        (Some(ast), _) => {
            if !ast.is_object() {
                return Err(CliError::failure("the equation AST must be a JSON object"));
            }
            let normalized = engine.normalize_ast(ast)?;
            if normalized.is_object() {
                normalized
            } else {
                ast.clone()
            }
        }
        (None, Some(latex)) => {
            if latex.trim().is_empty() {
                return Err(CliError::usage("the LaTeX input is empty"));
            }
            engine.parse_latex(latex)?
        }
        (None, None) => {
            return Err(CliError::usage("provide an equation with --latex or --input"));
        }
    };
    let latex = engine.to_latex(&ast)?;
    Ok((ast, latex))
}

/// Identity overrides used when an existing equation is rebuilt in place.
#[derive(Debug, Clone, Default)]
pub struct EquationIdentity {
    /// Keep this equation id instead of generating a fresh one.
    pub id: Option<String>,
    /// Keep this revision number instead of starting at 1.
    pub rev: Option<u32>,
    /// Keep the original creation timestamp.
    pub created: Option<String>,
    /// Keep the original update timestamp.
    pub updated: Option<String>,
    /// Payload source token overriding the request source.
    pub source: Option<String>,
    /// Sequential value written into the numbering record.
    pub number_value: Option<i64>,
}

/// Build an own equation at a given font size, resolution and colour.
pub fn build_equation(
    engine: &Engine,
    request: &EquationRequest,
    font_pt: f64,
    dpi: u32,
    color: &str,
) -> CliResult<BuiltEquation> {
    build_equation_with_identity(
        engine,
        request,
        font_pt,
        dpi,
        color,
        &EquationIdentity::default(),
    )
}

/// Build an own equation with equation size and spacing preferences.
pub fn build_equation_with_preferences(
    engine: &Engine,
    request: &EquationRequest,
    font_pt: f64,
    dpi: u32,
    color: &str,
    preferences: Option<&Value>,
) -> CliResult<BuiltEquation> {
    build_equation_with_identity_and_preferences(
        engine,
        request,
        font_pt,
        dpi,
        color,
        &EquationIdentity::default(),
        preferences,
    )
}

/// Build an own equation, optionally keeping the identity of the equation it
/// replaces (id, revision, timestamps, source and number value).
pub fn build_equation_with_identity(
    engine: &Engine,
    request: &EquationRequest,
    font_pt: f64,
    dpi: u32,
    color: &str,
    identity: &EquationIdentity,
) -> CliResult<BuiltEquation> {
    build_equation_with_identity_and_preferences(
        engine,
        request,
        font_pt,
        dpi,
        color,
        identity,
        None,
    )
}

/// Build an own equation with equation size and spacing preferences from an
/// `.eqp` preference object (`{ sizes, spacing, styles }`).
pub fn build_equation_with_identity_and_preferences(
    engine: &Engine,
    request: &EquationRequest,
    font_pt: f64,
    dpi: u32,
    color: &str,
    identity: &EquationIdentity,
    preferences: Option<&Value>,
) -> CliResult<BuiltEquation> {
    let (ast, latex) = resolve_equation(engine, request)?;
    let prefs = preferences.filter(|value| value.is_object());
    let sizes = prefs.and_then(|value| value.get("sizes"));
    let spacing = prefs.and_then(|value| value.get("spacing"));
    let rendered = engine.render_for_document_with_preferences(
        &ast,
        font_pt,
        dpi,
        color,
        sizes,
        spacing,
    )?;
    let metrics = rendered.metrics;
    let (png_plain, _, _) = rasterize_svg(&rendered.svg, 1.0, Some([255, 255, 255, 255]))?;

    let id = identity
        .id
        .clone()
        .filter(|value| formularly_core::constants::is_valid_id(value))
        .unwrap_or_else(new_equation_id);
    let rev = identity.rev.unwrap_or(1).max(1);
    let kind = if request.inline { "inline" } else { "display" };
    let mut style = Map::new();
    style.insert("size_pt".to_string(), json!(font_pt));
    style.insert("color".to_string(), json!(color));
    let style_value = Value::Object(style);

    let render = formularly_core::model::derive_render(
        metrics.width_pt,
        metrics.height_pt,
        metrics.descent_pt,
        &formularly_core::model::RenderOptions {
            font_size_pt: font_pt,
            dpi: dpi as i64,
            color,
            media: None,
        },
    );

    let now = utc_now_iso();
    let created = identity.created.clone().unwrap_or_else(|| now.clone());
    let updated = identity.updated.clone().unwrap_or(now);
    let source = identity.source.as_deref().unwrap_or(&request.source);
    let mut payload = Map::new();
    payload.insert("format".to_string(), json!(PAYLOAD_FORMAT));
    payload.insert("version".to_string(), json!(PAYLOAD_VERSION));
    payload.insert("id".to_string(), json!(id));
    payload.insert("rev".to_string(), json!(rev));
    payload.insert("kind".to_string(), json!(kind));
    payload.insert("source".to_string(), json!(normalize_source(source)));
    payload.insert("created".to_string(), json!(created));
    payload.insert("updated".to_string(), json!(updated));
    payload.insert("ast".to_string(), ast.clone());
    payload.insert("latex".to_string(), json!(latex));
    payload.insert("style".to_string(), style_value.clone());
    payload.insert("render".to_string(), json!(render.clone()));
    let mut metadata = Map::new();
    if !request.title.is_empty() {
        metadata.insert("title".to_string(), json!(request.title));
    }
    if !request.description.is_empty() {
        metadata.insert("description".to_string(), json!(request.description));
    }
    if !metadata.is_empty() {
        payload.insert("metadata".to_string(), Value::Object(metadata));
    }
    if let Some(preferences) = prefs {
        let mut extra = Map::new();
        extra.insert("preferences".to_string(), preferences.clone());
        payload.insert("extra".to_string(), Value::Object(extra));
    }
    if request.numbered {
        let mut numbering = Map::new();
        numbering.insert("enabled".to_string(), json!(true));
        numbering.insert("template".to_string(), json!("({n})"));
        // A caller that knows the equation's number (for example an in-place
        // update that keeps the current number) pins it; a batch export leaves
        // the value out so the document writer assigns 1, 2, 3, ... in order.
        if let Some(number) = identity.number_value {
            let number = number.max(1);
            numbering.insert("value".to_string(), json!(number));
            numbering.insert("display".to_string(), json!(format!("({number})")));
        }
        payload.insert("numbering".to_string(), Value::Object(numbering));
    }

    // Content hashes: AST, semantic projection, presentation and payload.
    let mut hashes = Map::new();
    hashes.insert(
        "ast".to_string(),
        json!(formularly_core::canonical::ast_hash(&ast)
            .map_err(|e| CliError::failure(format!("cannot hash AST: {e}")))?),
    );
    hashes.insert(
        "semantic".to_string(),
        json!(formularly_core::canonical::semantic_hash(&ast)
            .map_err(|e| CliError::failure(format!("cannot hash AST: {e}")))?),
    );
    hashes.insert(
        "format".to_string(),
        json!(formularly_core::canonical::format_hash(&ast, Some(&style_value), Some(&render))
            .map_err(|e| CliError::failure(format!("cannot hash presentation: {e}")))?),
    );
    payload.insert("hashes".to_string(), Value::Object(hashes.clone()));
    let payload_value = Value::Object(payload);
    let digest = formularly_core::canonical::payload_hash(&payload_value)
        .map_err(|e| CliError::failure(format!("cannot hash payload: {e}")))?;
    hashes.insert("payload".to_string(), json!(digest));
    let mut payload = payload_value;
    if let Some(object) = payload.as_object_mut() {
        object.insert("hashes".to_string(), Value::Object(hashes));
    }
    let payload_json = canonical_json(&payload);

    let svg = decorate_svg(&rendered.svg, &payload_json, &id, rev, kind);
    let png = add_png_metadata(&png_plain, &payload_json, &metrics)?;

    Ok(BuiltEquation {
        id,
        rev,
        kind: kind.to_string(),
        ast,
        latex,
        style: style_value,
        render,
        metrics,
        payload,
        payload_json,
        svg,
        png,
        png_plain,
    })
}

/// Insert payload metadata into the engine's SVG text.
pub fn decorate_svg(svg: &str, payload_json: &str, id: &str, rev: u32, kind: &str) -> String {
    let Some(start_end) = svg.find('>') else {
        return svg.to_string();
    };
    let (open, rest) = svg.split_at(start_end);
    let self_closing = open.ends_with('/');
    let open_clean = if self_closing { &open[..open.len() - 1] } else { open };
    let attrs = format!(
        "{open_clean} data-formularly-id=\"{}\" data-formularly-rev=\"{}\" data-formularly-kind=\"{}\">",
        xml_escape_attr(id),
        rev,
        xml_escape_attr(kind)
    );
    let metadata = format!(
        "<metadata id=\"formularly-equation\">{}</metadata>",
        xml_escape_text(payload_json)
    );
    format!("{attrs}{metadata}{rest}")
}

pub fn xml_escape_text(text: &str) -> String {
    text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

pub fn xml_escape_attr(text: &str) -> String {
    xml_escape_text(text).replace('"', "&quot;")
}

fn crc32(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xFFFF_FFFF;
    for byte in data {
        crc ^= *byte as u32;
        for _ in 0..8 {
            let mask = (crc & 1).wrapping_neg();
            crc = (crc >> 1) ^ (0xEDB8_8320 & mask);
        }
    }
    !crc
}

fn png_chunk(kind: &[u8; 4], data: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + 12);
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    out.extend_from_slice(kind);
    out.extend_from_slice(data);
    let mut crc_input = Vec::with_capacity(data.len() + 4);
    crc_input.extend_from_slice(kind);
    crc_input.extend_from_slice(data);
    out.extend_from_slice(&crc32(&crc_input).to_be_bytes());
    out
}

fn itxt_chunk(keyword: &str, text: &str) -> Vec<u8> {
    let mut data = Vec::new();
    data.extend_from_slice(keyword.as_bytes());
    data.push(0);
    data.push(0); // uncompressed
    data.push(0); // compression method
    data.push(0); // empty language tag
    data.push(0); // empty translated keyword
    data.extend_from_slice(text.as_bytes());
    png_chunk(b"iTXt", &data)
}

fn text_chunk(keyword: &str, text: &str) -> Vec<u8> {
    let mut data = Vec::new();
    data.extend_from_slice(keyword.as_bytes());
    data.push(0);
    data.extend_from_slice(text.as_bytes());
    png_chunk(b"tEXt", &data)
}

/// Add the payload, metrics and software text chunks to a PNG image.
pub fn add_png_metadata(png: &[u8], payload_json: &str, metrics: &Metrics) -> CliResult<Vec<u8>> {
    const SIGNATURE: [u8; 8] = [0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A];
    if png.len() < 33 || png[..8] != SIGNATURE {
        return Err(CliError::failure("rendered picture is not a PNG image"));
    }
    let ihdr_len = u32::from_be_bytes([png[8], png[9], png[10], png[11]]) as usize;
    let ihdr_end = 8 + 12 + ihdr_len;
    if ihdr_end > png.len() || &png[12..16] != b"IHDR" {
        return Err(CliError::failure("rendered PNG has no IHDR chunk"));
    }
    let mut out = Vec::with_capacity(png.len() + payload_json.len() + 160);
    out.extend_from_slice(&png[..ihdr_end]);
    out.extend_from_slice(&itxt_chunk("formularly.equation", payload_json));
    out.extend_from_slice(&text_chunk("formularly.metrics", &metrics.compact_json()));
    out.extend_from_slice(&text_chunk(
        "Software",
        &format!("Formularly {}", formularly_core::PRODUCT_VERSION),
    ));
    out.extend_from_slice(&png[ihdr_end..]);
    Ok(out)
}

/// Extract PNG text chunks (keyword, text) from a PNG image.
pub fn png_text_chunks(png: &[u8]) -> Vec<(String, String)> {
    let mut out = Vec::new();
    if png.len() < 8 {
        return out;
    }
    let mut offset = 8usize;
    while offset + 8 <= png.len() {
        let len = u32::from_be_bytes([png[offset], png[offset + 1], png[offset + 2], png[offset + 3]])
            as usize;
        let kind = &png[offset + 4..offset + 8];
        let data_start = offset + 8;
        let data_end = data_start.saturating_add(len);
        if data_end + 4 > png.len() {
            break;
        }
        let data = &png[data_start..data_end];
        if kind == b"tEXt" {
            if let Some(zero) = data.iter().position(|b| *b == 0) {
                let key = String::from_utf8_lossy(&data[..zero]).to_string();
                let text = String::from_utf8_lossy(&data[zero + 1..]).to_string();
                out.push((key, text));
            }
        } else if kind == b"iTXt" {
            if let Some(zero) = data.iter().position(|b| *b == 0) {
                let key = String::from_utf8_lossy(&data[..zero]).to_string();
                let rest = &data[zero + 1..];
                if rest.len() >= 2 {
                    let compressed = rest[0] == 1;
                    let mut cursor = 2usize;
                    if let Some(end) = rest[cursor..].iter().position(|b| *b == 0) {
                        cursor += end + 1;
                    }
                    if let Some(end) = rest[cursor..].iter().position(|b| *b == 0) {
                        cursor += end + 1;
                    }
                    if !compressed && cursor <= rest.len() {
                        let text = String::from_utf8_lossy(&rest[cursor..]).to_string();
                        out.push((key, text));
                    }
                }
            }
        } else if kind == b"IEND" {
            break;
        }
        offset = data_end + 4;
    }
    out
}

/// Find the own equation payload embedded in a PNG image.
pub fn png_payload(png: &[u8]) -> Option<Value> {
    for (key, text) in png_text_chunks(png) {
        if key == "formularly.equation" || key == "formularly:equation" || key == "feq.equation" || key == "Formularly" {
            if let Ok(value) = serde_json::from_str::<Value>(&text) {
                return Some(value);
            }
        }
    }
    None
}

/// Default colour helper used when a command does not pass one.
pub fn default_color() -> String {
    DEFAULT_COLOR.to_string()
}

/// Default font size for documents.
pub fn default_font_pt() -> f64 {
    DEFAULT_FONT_PT
}

/// Default picture resolution.
pub fn default_dpi() -> u32 {
    DEFAULT_DPI
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn canonical_json_sorts_keys_and_stays_compact() {
        let value = json!({"b": 1, "a": {"z": true, "m": [2, 1]}});
        assert_eq!(canonical_json(&value), r#"{"a":{"m":[2,1],"z":true},"b":1}"#);
    }

    #[test]
    fn formats_utc_timestamps() {
        assert_eq!(format_utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(format_utc(951_782_400), "2000-02-29T00:00:00Z");
        assert_eq!(format_utc(1_767_225_600), "2026-01-01T00:00:00Z");
    }

    #[test]
    fn equation_ids_and_hashes() {
        let first = new_equation_id();
        let second = new_equation_id();
        assert!(first.starts_with("eq_"));
        assert_eq!(first.len(), 15);
        assert_ne!(first, second);
        assert!(first[3..].chars().all(|ch| b"0123456789ABCDEFGHJKMNPQRSTVWXYZ".contains(&(ch as u8))));
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn sources_are_normalised() {
        assert_eq!(normalize_source("legacy-omml"), "legacy-omml");
        assert_eq!(normalize_source("editor"), "editor");
        assert_eq!(normalize_source("something-else"), "import");
    }

    #[test]
    fn png_metadata_round_trip() {
        let mut png = Vec::new();
        png.extend_from_slice(b"\x89PNG\r\n\x1a\n");
        png.extend_from_slice(&png_chunk(b"IHDR", &[0, 0, 0, 1, 0, 0, 0, 1, 8, 6, 0, 0, 0]));
        png.extend_from_slice(&png_chunk(b"IEND", &[]));
        let metrics = crate::engine::Metrics::from_layout(1.0, 0.8, 0.2, 12.0, 300);
        let payload = r#"{"format":"formularly-equation","id":"eq_TEST","version":1}"#;
        let decorated = add_png_metadata(&png, payload, &metrics).unwrap();
        let chunks = png_text_chunks(&decorated);
        assert!(chunks.iter().any(|(key, text)| key == "formularly.equation" && text == payload));
        assert!(chunks
            .iter()
            .any(|(key, text)| key == "formularly.metrics" && text.contains("\"dpi\":300")));
        assert!(chunks
            .iter()
            .any(|(key, text)| key == "Software" && text == "Formularly 0.4.1.0"));
        assert_eq!(png_payload(&decorated).unwrap()["id"], "eq_TEST");
        assert_eq!(&decorated[decorated.len() - 12..], &png[png.len() - 12..]);
    }

    #[test]
    fn svg_metadata_is_inserted_after_the_root_tag() {
        let svg = r#"<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>"#;
        let decorated = decorate_svg(svg, r#"{"id":"eq_X","latex":"x<y"}"#, "eq_X", 2, "display");
        assert!(decorated.starts_with("<svg xmlns="));
        assert!(decorated.contains("data-formularly-id=\"eq_X\""));
        assert!(decorated.contains("data-formularly-rev=\"2\""));
        assert!(decorated.contains("data-formularly-kind=\"display\""));
        assert!(decorated.contains("<metadata id=\"formularly-equation\">"));
        assert!(decorated.contains("x&lt;y"));
    }
}
