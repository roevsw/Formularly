//! HTML clipboard flavour for Formularly equations.
//!
//! The fragment is one carrier element (an `<img>` for inline equations or a
//! centred `<div>` for display equations) with the lossless payload in a
//! `data-formularly-equation` attribute.  The picture data URI carries the same
//! payload in its PNG/SVG metadata, so a paste target that keeps only the image
//! still holds the equation.  `build_cf_html` adds the Windows `HTML Format`
//! header and `parse_cf_html` reads either wrapped or plain HTML.

use std::sync::OnceLock;

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use regex::Regex;
use serde_json::Value;

use super::b64::{b64url_decode, b64url_encode};
use super::formats::{build_cf_html, parse_cf_html};
use super::{pngmeta, svgmeta};

pub const PAYLOAD_ATTR: &str = "data-formularly-equation";
pub const PAYLOAD_ATTR_ALT: &str = "data-formularly-payload";
pub const META_NAME: &str = "formularly-equation";
pub const COMMENT_PREFIX: &str = "formularly-equation:";
pub const START_MARKER: &str = "<!--StartFragment-->";
pub const END_MARKER: &str = "<!--EndFragment-->";

fn fmt_num(value: Option<&Value>) -> String {
    let number = match value.and_then(|v| v.as_f64()) {
        Some(number) => number,
        None => return "0".to_string(),
    };
    if number.fract() == 0.0 && number.abs() < 1e15 {
        return format!("{:.0}", number);
    }
    let mut text = format!("{:.4}", number);
    while text.ends_with('0') {
        text.pop();
    }
    if text.ends_with('.') {
        text.pop();
    }
    if text.is_empty() || text == "-0" {
        "0".to_string()
    } else {
        text
    }
}

fn css_style(payload: &Value, display: bool) -> String {
    let size = payload.get("size").filter(|v| v.is_object());
    let Some(size) = size else { return String::new() };
    let mut parts = vec![
        format!("width:{}pt", fmt_num(size.get("width"))),
        format!("height:{}pt", fmt_num(size.get("height"))),
    ];
    if !display {
        let baseline = size.get("baseline").and_then(|v| v.as_f64()).unwrap_or(0.0);
        if baseline != 0.0 {
            parts.push(format!("vertical-align:-{}pt", fmt_num(size.get("baseline"))));
        }
    }
    parts.join(";")
}

fn html_escape(text: &str, quote: bool) -> String {
    let mut out = text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
    if quote {
        out = out.replace('"', "&quot;");
    } else {
        out = out.replace('"', "&quot;");
    }
    out
}

fn alt_text(payload: &Value) -> String {
    if let Some(metadata) = payload.get("metadata").and_then(|v| v.as_object()) {
        for key in ["description", "title", "alt"] {
            if let Some(value) = metadata.get(key).and_then(|v| v.as_str()) {
                let trimmed = value.trim();
                if !trimmed.is_empty() {
                    return trimmed.to_string();
                }
            }
        }
    }
    if let Some(latex) = payload.get("latex").and_then(|v| v.as_str()) {
        let trimmed = latex.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    "Equation".to_string()
}

fn carrier_attrs(payload: &Value, token: &str) -> String {
    let id = payload.get("id").map(|v| match v {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }).unwrap_or_default();
    let rev = payload.get("rev").map(|v| match v {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }).unwrap_or_else(|| "1".to_string());
    let kind = payload.get("kind").and_then(|v| v.as_str()).unwrap_or("display").to_string();
    [
        format!("{}=\"{}\"", PAYLOAD_ATTR, token),
        format!("data-formularly-id=\"{}\"", html_escape(&id, true)),
        format!("data-formularly-rev=\"{}\"", html_escape(&rev, true)),
        format!("data-formularly-kind=\"{}\"", html_escape(&kind, true)),
    ]
    .join(" ")
}

fn with_payload_bytes(
    png_bytes: Option<Vec<u8>>,
    svg_bytes: Option<Vec<u8>>,
    payload_bytes: &[u8],
) -> (Option<Vec<u8>>, Option<Vec<u8>>) {
    let png = png_bytes.map(|bytes| {
        if pngmeta::extract_png_payload(&bytes, None).is_none() {
            pngmeta::attach_png_payload(&bytes, payload_bytes, None).unwrap_or(bytes)
        } else {
            bytes
        }
    });
    let svg = svg_bytes.map(|bytes| {
        if svgmeta::extract_svg_payload(&bytes, "any").is_none() {
            svgmeta::attach_svg_payload(&bytes, payload_bytes, "metadata").unwrap_or(bytes)
        } else {
            bytes
        }
    });
    (png, svg)
}

/// Return the carrier element (inline `<img>` or centred display block).
pub fn build_html_fragment(
    payload: &Value,
    payload_bytes: &[u8],
    png_bytes: Option<&[u8]>,
    svg_bytes: Option<&[u8]>,
    include_script: bool,
) -> String {
    let (png_bytes, svg_bytes) = with_payload_bytes(
        png_bytes.map(|b| b.to_vec()),
        svg_bytes.map(|b| b.to_vec()),
        payload_bytes,
    );
    let token = b64url_encode(payload_bytes);
    let attrs = carrier_attrs(payload, &token);
    let alt = html_escape(&alt_text(payload), true);
    let kind = payload.get("kind").and_then(|v| v.as_str()).unwrap_or("display");
    let display = kind != "inline";
    let style = css_style(payload, display);
    let image_tag = if let Some(png) = &png_bytes {
        let b64 = STANDARD.encode(png);
        Some(format!(
            "<img src=\"data:image/png;base64,{}\" alt=\"{}\"{} />",
            b64,
            alt,
            if style.is_empty() { String::new() } else { format!(" style=\"{}\"", style) }
        ))
    } else if let Some(svg) = &svg_bytes {
        let b64 = STANDARD.encode(svg);
        Some(format!(
            "<img src=\"data:image/svg+xml;base64,{}\" alt=\"{}\"{} />",
            b64,
            alt,
            if style.is_empty() { String::new() } else { format!(" style=\"{}\"", style) }
        ))
    } else {
        None
    };
    let mut fragment;
    if display {
        let inner = match &image_tag {
            Some(tag) => tag.clone(),
            None => html_escape(&alt_text(payload), false),
        };
        fragment = format!(
            "<div class=\"formularly-equation formularly-equation-display\" style=\"text-align:center\" {}>{}</div>",
            attrs, inner
        );
        if image_tag.is_some() {
            fragment = fragment.replacen("<img ", &format!("<img {} ", attrs), 1);
        }
    } else if let Some(tag) = &image_tag {
        fragment = tag.replacen(" />", &format!(" {} />", attrs), 1);
    } else {
        let style_attr = if style.is_empty() { String::new() } else { format!(" style=\"{}\"", style) };
        fragment = format!(
            "<span class=\"formularly-equation\" {}{}>{}</span>",
            attrs,
            style_attr,
            html_escape(&alt_text(payload), false)
        );
    }
    if include_script {
        fragment.push_str(&format!(
            "<script type=\"application/json\" {}=\"{}\"></script>",
            PAYLOAD_ATTR, token
        ));
    }
    fragment
}

/// Full HTML document around the carrier (optional CF_HTML fragment markers).
pub fn build_html_document(
    payload: &Value,
    payload_bytes: &[u8],
    png_bytes: Option<&[u8]>,
    svg_bytes: Option<&[u8]>,
    markers: bool,
    include_script: bool,
) -> String {
    let token = b64url_encode(payload_bytes);
    let fragment = build_html_fragment(payload, payload_bytes, png_bytes, svg_bytes, include_script);
    let body = if markers {
        format!("{}\n{}\n{}", START_MARKER, fragment, END_MARKER)
    } else {
        fragment
    };
    let title = html_escape(&alt_text(payload), false);
    format!(
        "<!DOCTYPE html>\n<html>\n<!--[if gte mso 9]><xml><o:OfficeDocumentSettings xmlns:o=\"urn:schemas-microsoft-com:office:office\"><o:AllowPNG/></o:OfficeDocumentSettings></xml><![endif]-->\n<head>\n<meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\">\n<meta name=\"{}\" content=\"{}\">\n<title>{}</title>\n</head>\n<body>\n{}\n</body>\n</html>\n",
        META_NAME, token, title, body
    )
}

// ---------------------------------------------------------------------------
// Extraction
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Default, PartialEq)]
pub struct HtmlExtraction {
    pub payload_bytes: Option<Vec<u8>>,
    pub source: Option<String>,
    pub candidates: Vec<String>,
    pub legacy: Option<String>,
}

fn looks_like_payload(raw: &[u8]) -> bool {
    let stripped = raw.strip_prefix(b" \t\r\n").unwrap_or(raw);
    if !stripped.starts_with(b"{") {
        return false;
    }
    let Ok(text) = std::str::from_utf8(raw) else { return false };
    let Ok(Value::Object(obj)) = serde_json::from_str::<Value>(text) else { return false };
    obj.contains_key("ast")
        || obj.get("type").and_then(|v| v.as_str()) == Some("math")
        || matches!(obj.get("format").and_then(|v| v.as_str()), Some("equation-editor") | Some("formularly-equation"))
}

fn decode_text_token(value: &str) -> Option<Vec<u8>> {
    let text = value.trim();
    if text.is_empty() {
        return None;
    }
    if text.starts_with('{') {
        let raw = text.as_bytes().to_vec();
        return if looks_like_payload(&raw) { Some(raw) } else { None };
    }
    let raw = b64url_decode(text).ok()?;
    if looks_like_payload(&raw) {
        Some(raw)
    } else {
        None
    }
}

fn parse_data_uri(uri: &str) -> Option<(String, Vec<u8>)> {
    let text = uri.trim();
    if !text.to_lowercase().starts_with("data:") {
        return None;
    }
    let body = &text[5..];
    let comma = body.find(',')?;
    let meta = body[..comma].to_lowercase();
    let data = &body[comma + 1..];
    let mime = meta.split(';').next().unwrap_or("").to_string();
    let mime = if mime.is_empty() { "text/plain".to_string() } else { mime };
    let raw = if meta.contains(";base64") {
        let cleaned: String = data.chars().filter(|c| !c.is_whitespace()).collect();
        STANDARD.decode(cleaned.as_bytes()).ok()?
    } else {
        let mut out = Vec::new();
        let bytes = data.as_bytes();
        let mut i = 0;
        while i < bytes.len() {
            if bytes[i] == b'%' && i + 2 < bytes.len() {
                if let Ok(value) = u8::from_str_radix(&data[i + 1..i + 3], 16) {
                    out.push(value);
                    i += 3;
                    continue;
                }
            }
            out.push(bytes[i]);
            i += 1;
        }
        out
    };
    Some((mime, raw))
}

fn unescape_html(text: &str) -> String {
    let mut out = String::new();
    let mut rest = text;
    while let Some(index) = rest.find('&') {
        out.push_str(&rest[..index]);
        let after = &rest[index..];
        let Some(semi) = after.find(';').filter(|s| *s <= 10) else {
            out.push('&');
            rest = &after[1..];
            continue;
        };
        let entity = &after[1..semi];
        let replacement = match entity {
            "amp" => Some('&'),
            "lt" => Some('<'),
            "gt" => Some('>'),
            "quot" => Some('"'),
            "apos" | "#39" => Some('\''),
            "nbsp" => Some('\u{a0}'),
            _ => {
                if let Some(hex) = entity.strip_prefix("#x").or_else(|| entity.strip_prefix("#X")) {
                    u32::from_str_radix(hex, 16).ok().and_then(char::from_u32)
                } else if let Some(dec) = entity.strip_prefix('#') {
                    dec.parse::<u32>().ok().and_then(char::from_u32)
                } else {
                    None
                }
            }
        };
        if let Some(ch) = replacement {
            out.push(ch);
            rest = &after[semi + 1..];
        } else {
            out.push('&');
            rest = &after[1..];
        }
    }
    out.push_str(rest);
    out
}

fn parse_attrs(tag_body: &str) -> Vec<(String, String)> {
    let mut attrs = Vec::new();
    let bytes = tag_body.as_bytes();
    let mut i = 0;
    // Skip the tag name.
    while i < bytes.len() && !bytes[i].is_ascii_whitespace() && bytes[i] != b'>' && bytes[i] != b'/' {
        i += 1;
    }
    while i < bytes.len() {
        while i < bytes.len() && (bytes[i].is_ascii_whitespace() || bytes[i] == b'/') {
            i += 1;
        }
        if i >= bytes.len() || bytes[i] == b'>' {
            break;
        }
        let start = i;
        while i < bytes.len() && !bytes[i].is_ascii_whitespace() && bytes[i] != b'=' && bytes[i] != b'>' && bytes[i] != b'/' {
            i += 1;
        }
        let name = tag_body[start..i].to_lowercase();
        while i < bytes.len() && bytes[i].is_ascii_whitespace() {
            i += 1;
        }
        let mut value = String::new();
        if i < bytes.len() && bytes[i] == b'=' {
            i += 1;
            while i < bytes.len() && bytes[i].is_ascii_whitespace() {
                i += 1;
            }
            if i < bytes.len() && (bytes[i] == b'"' || bytes[i] == b'\'') {
                let quote = bytes[i];
                i += 1;
                let vstart = i;
                while i < bytes.len() && bytes[i] != quote {
                    i += 1;
                }
                value = tag_body[vstart..i].to_string();
                if i < bytes.len() {
                    i += 1;
                }
            } else {
                let vstart = i;
                while i < bytes.len() && !bytes[i].is_ascii_whitespace() && bytes[i] != b'>' {
                    i += 1;
                }
                value = tag_body[vstart..i].to_string();
            }
        }
        if !name.is_empty() {
            attrs.push((name, unescape_html(&value)));
        }
    }
    attrs
}

fn svg_block_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?is)<svg\b[^>]*>.*?</svg\s*>").unwrap())
}

/// Find a Formularly payload in HTML attributes, scripts, metadata or pictures.
pub fn extract_html(html_text: &str) -> HtmlExtraction {
    let text = if html_text.chars().take(512).collect::<String>().contains("StartHTML:") {
        parse_cf_html(html_text.as_bytes(), true)
    } else {
        html_text.to_string()
    };
    let mut items: Vec<(String, String)> = Vec::new();
    let lower = text.to_lowercase();
    let bytes = text.as_bytes();
    let mut pos = 0usize;
    while let Some(found) = text[pos..].find('<') {
        let start = pos + found;
        let lower_rest = &lower[start..];
        if lower_rest.starts_with("<!--") {
            if let Some(end) = text[start + 4..].find("-->") {
                let content = &text[start + 4..start + 4 + end];
                let trimmed = content.trim();
                if let Some(rest) = trimmed.strip_prefix(COMMENT_PREFIX) {
                    let token = rest.trim();
                    if !token.is_empty() && !token.chars().any(|c| c.is_whitespace()) {
                        items.push(("html-comment".into(), token.to_string()));
                    }
                }
                pos = start + 4 + end + 3;
                continue;
            }
            break;
        }
        if lower_rest.starts_with("<!") || lower_rest.starts_with("<?") {
            if let Some(end) = text[start..].find('>') {
                pos = start + end + 1;
                continue;
            }
            break;
        }
        // Find the end of the start tag, respecting quotes.
        let mut i = start + 1;
        let mut quote: Option<u8> = None;
        let mut tag_end = None;
        while i < bytes.len() {
            let b = bytes[i];
            match quote {
                Some(q) => {
                    if b == q {
                        quote = None;
                    }
                }
                None => match b {
                    b'"' | b'\'' => quote = Some(b),
                    b'>' => {
                        tag_end = Some(i);
                        break;
                    }
                    _ => {}
                },
            }
            i += 1;
        }
        let Some(tag_end) = tag_end else { break };
        let tag_body = &text[start + 1..tag_end];
        let tag_name: String = tag_body
            .chars()
            .take_while(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | ':'))
            .collect::<String>()
            .to_lowercase();
        let attrs = parse_attrs(tag_body);
        let get = |name: &str| attrs.iter().find(|(k, _)| k == name).map(|(_, v)| v.clone());
        for name in [PAYLOAD_ATTR, PAYLOAD_ATTR_ALT] {
            if let Some(value) = get(name) {
                if !value.is_empty() {
                    items.push(("html-attr".into(), value));
                }
            }
        }
        if tag_name == "meta"
            && get("name").map(|v| v.to_lowercase()) == Some(META_NAME.to_string())
        {
            if let Some(content) = get("content") {
                if !content.is_empty() {
                    items.push(("html-meta".into(), content));
                }
            }
        }
        for attr_name in ["src", "href", "xlink:href", "data"] {
            if let Some(value) = get(attr_name) {
                if value.to_lowercase().starts_with("data:image/") {
                    items.push(("data-uri".into(), value));
                }
            }
        }
        let mut next_pos = tag_end + 1;
        if tag_name == "script" {
            let looks_like_carrier = get(PAYLOAD_ATTR).map(|v| !v.is_empty()).unwrap_or(false)
                || (get("type").map(|v| v.to_lowercase().contains("json")).unwrap_or(false)
                    && format!(
                        "{} {}",
                        get("id").unwrap_or_default(),
                        get("class").unwrap_or_default()
                    )
                    .to_lowercase()
                    .contains("formularly"));
            if looks_like_carrier {
                if let Some(end_rel) = lower[next_pos..].find("</script") {
                    let content = &text[next_pos..next_pos + end_rel];
                    items.push(("html-script".into(), content.to_string()));
                    if let Some(close) = lower[next_pos + end_rel..].find('>') {
                        next_pos = next_pos + end_rel + close + 1;
                    }
                }
            }
        } else if tag_name == "annotation"
            && get("encoding").map(|v| v.to_lowercase().contains("formularly-equation")).unwrap_or(false)
        {
            if let Some(end_rel) = lower[next_pos..].find("</annotation") {
                let content = &text[next_pos..next_pos + end_rel];
                items.push(("html-annotation".into(), content.to_string()));
                if let Some(close) = lower[next_pos + end_rel..].find('>') {
                    next_pos = next_pos + end_rel + close + 1;
                }
            }
        }
        pos = next_pos.max(start + 1);
    }
    let mut result = HtmlExtraction::default();
    let mut candidates: Vec<(String, Vec<u8>)> = Vec::new();
    for (kind, value) in &items {
        if kind == "data-uri" {
            let Some((mime, raw)) = parse_data_uri(value) else { continue };
            if mime == "image/png" {
                if let Some(data) = pngmeta::extract_png_payload(&raw, None) {
                    candidates.push(("html-png".into(), data));
                }
            } else if mime == "image/svg+xml" {
                if let Some(data) = svgmeta::extract_svg_payload(&raw, "any") {
                    candidates.push(("html-svg".into(), data));
                }
            }
            continue;
        }
        if let Some(data) = decode_text_token(value) {
            candidates.push((kind.clone(), data));
        }
    }
    for matched in svg_block_re().find_iter(&text) {
        if let Some(data) = svgmeta::extract_svg_payload(matched.as_str().as_bytes(), "any") {
            candidates.push(("html-inline-svg".into(), data));
        }
    }
    result.candidates = candidates.iter().map(|(kind, _)| kind.clone()).collect();
    if let Some((kind, data)) = candidates.first() {
        result.source = Some(kind.clone());
        result.payload_bytes = Some(data.clone());
    }
    let lower_text = text.to_lowercase();
    let math_re = Regex::new(r"<\s*math[\s>]").unwrap();
    if math_re.is_match(&lower_text) {
        result.legacy = Some("mathml".into());
    } else if lower_text.contains("msequation")
        || lower_text.contains("omath")
        || lower_text.contains("urn:schemas-microsoft-com:office:math")
    {
        result.legacy = Some("omml".into());
    }
    result
}

/// Extract HTML from bytes (CF_HTML or UTF-8) and return the payload.
pub fn extract_html_bytes(data: &[u8]) -> HtmlExtraction {
    let text = if data.starts_with(&[0xff, 0xfe]) || data.starts_with(&[0xfe, 0xff]) {
        parse_cf_html(data, true)
    } else {
        let raw = data.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(data);
        String::from_utf8_lossy(raw).into_owned()
    };
    extract_html(&text)
}

pub fn extract_html_payload(html_text: &str) -> Option<Vec<u8>> {
    extract_html(html_text).payload_bytes
}

#[allow(dead_code)]
fn cf_html(html: &str) -> Vec<u8> {
    build_cf_html(html, None)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn payload() -> Value {
        json!({"format": "formularly-equation", "version": 1,
               "id": "eq_ABC123DEF456", "rev": 2, "kind": "display", "latex": "x^2",
               "ast": {"version": 1, "type": "math", "style": "display",
                       "children": [{"type": "char", "value": "x", "role": "variable"}]},
               "size": {"width": 96.3, "height": 34.6, "baseline": 12.0, "unit": "pt"}})
    }

    fn png_bytes() -> Vec<u8> {
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&2u32.to_be_bytes());
        ihdr.extend_from_slice(&2u32.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        let mut out = pngmeta::PNG_SIGNATURE.to_vec();
        out.extend_from_slice(&pngmeta::make_chunk(b"IHDR", &ihdr).unwrap());
        let mut compress = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
        use std::io::Write;
        compress.write_all(&[0, 0, 0, 0, 0]).unwrap();
        let idat = compress.finish().unwrap();
        out.extend_from_slice(&pngmeta::make_chunk(b"IDAT", &idat).unwrap());
        out.extend_from_slice(&pngmeta::make_chunk(b"IEND", &[]).unwrap());
        out
    }

    #[test]
    fn fragment_and_document_round_trip() {
        let payload = payload();
        let payload_bytes = super::super::payload::canonical_json(&payload).unwrap().into_bytes();
        let png = png_bytes();
        let fragment = build_html_fragment(&payload, &payload_bytes, Some(&png), None, false);
        assert!(fragment.starts_with("<div class=\"formularly-equation formularly-equation-display\""));
        assert!(fragment.contains("data-formularly-equation=\""));
        assert!(fragment.contains("width:96.3pt;height:34.6pt"));
        assert!(fragment.contains("data:image/png;base64,"));
        let extraction = extract_html(&fragment);
        assert_eq!(extraction.payload_bytes.as_deref(), Some(payload_bytes.as_slice()));
        assert_eq!(extraction.source.as_deref(), Some("html-attr"));
        let document = build_html_document(&payload, &payload_bytes, Some(&png), None, true, true);
        assert!(document.starts_with("<!DOCTYPE html>"));
        assert!(document.contains("<!--StartFragment-->"));
        assert!(document.contains("<meta name=\"formularly-equation\""));
        let extraction = extract_html(&document);
        assert_eq!(extraction.source.as_deref(), Some("html-meta"));
        assert_eq!(extraction.payload_bytes.as_deref(), Some(payload_bytes.as_slice()));
        // Inline equations put the carrier on the image itself.
        let inline = json!({"format": "formularly-equation", "version": 1,
                            "id": "eq_1", "rev": 1, "kind": "inline", "latex": "x",
                            "ast": {"version": 1, "type": "math", "style": "inline", "children": []},
                            "size": {"width": 9.0, "height": 12.0, "baseline": 2.0}});
        let inline_bytes = super::super::payload::canonical_json(&inline).unwrap().into_bytes();
        let fragment = build_html_fragment(&inline, &inline_bytes, Some(&png), None, false);
        assert!(fragment.starts_with("<img "));
        assert!(fragment.contains("vertical-align:-2pt"));
        assert_eq!(extract_html(&fragment).payload_bytes.as_deref(), Some(inline_bytes.as_slice()));
    }

    #[test]
    fn extraction_from_script_meta_comment_and_data_uri() {
        let payload = payload();
        let payload_bytes = super::super::payload::canonical_json(&payload).unwrap().into_bytes();
        let token = b64url_encode(&payload_bytes);
        let script = format!("<html><script type=\"application/json\" data-formularly-equation=\"{}\"></script></html>", token);
        let extraction = extract_html(&script);
        assert_eq!(extraction.source.as_deref(), Some("html-attr"));
        let meta = format!("<html><head><meta name=\"Formularly-Equation\" content=\"{}\"></head></html>", token);
        assert_eq!(extract_html(&meta).payload_bytes.as_deref(), Some(payload_bytes.as_slice()));
        let comment = format!("<html><!-- formularly-equation: {} --><body></body></html>", token);
        assert_eq!(extract_html(&comment).source.as_deref(), Some("html-comment"));
        // A picture-only paste still carries the payload through PNG metadata.
        let png = pngmeta::attach_png_payload(&png_bytes(), &payload_bytes, None).unwrap();
        let b64 = STANDARD.encode(&png);
        let data_uri_html = format!("<html><body><img src=\"data:image/png;base64,{}\" /></body></html>", b64);
        let extraction = extract_html(&data_uri_html);
        assert_eq!(extraction.source.as_deref(), Some("html-png"));
        assert_eq!(extraction.payload_bytes.as_deref(), Some(payload_bytes.as_slice()));
        // Inline SVG blocks are read too.
        let svg = svgmeta::attach_svg_payload(b"<svg xmlns=\"http://www.w3.org/2000/svg\"><path/></svg>", &payload_bytes, "metadata").unwrap();
        let svg_html = format!("<html><body>{}</body></html>", String::from_utf8(svg).unwrap());
        assert_eq!(extract_html(&svg_html).source.as_deref(), Some("html-inline-svg"));
    }

    #[test]
    fn cf_html_wrapping_and_legacy_detection() {
        let payload = payload();
        let payload_bytes = super::super::payload::canonical_json(&payload).unwrap().into_bytes();
        let document = build_html_document(&payload, &payload_bytes, None, None, true, false);
        let wrapped = build_cf_html(&document, None);
        assert!(wrapped.starts_with(b"Version:0.9\r\n"));
        let extraction = extract_html_bytes(&wrapped);
        assert_eq!(extraction.source.as_deref(), Some("html-attr"));
        assert_eq!(extraction.payload_bytes.as_deref(), Some(payload_bytes.as_slice()));
        // Legacy carriers are detected but not decoded as own payloads.
        let mathml = "<html><body><math><mi>x</mi></math></body></html>";
        let extraction = extract_html(mathml);
        assert_eq!(extraction.legacy.as_deref(), Some("mathml"));
        assert!(extraction.payload_bytes.is_none());
        let omml = "<html><body><m:oMath/></body></html>";
        assert_eq!(extract_html(omml).legacy.as_deref(), Some("omml"));
        assert!(extract_html_payload("<html></html>").is_none());
        // Span fallback without a picture still carries the token.
        let fragment = build_html_fragment(&json!({"format": "formularly-equation", "id": "eq_1", "kind": "inline", "latex": "x",
                                                    "ast": {"type": "math", "children": []}}), &payload_bytes, None, None, true);
        assert!(fragment.starts_with("<span class=\"formularly-equation\""));
        assert!(fragment.contains("<script type=\"application/json\""));
        assert_eq!(extract_html(&fragment).payload_bytes.as_deref(), Some(payload_bytes.as_slice()));
    }
}
