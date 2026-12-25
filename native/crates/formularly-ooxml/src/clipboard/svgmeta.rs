//! SVG metadata carrier for Formularly equation pictures.
//!
//! The payload lives in one of two places, both harmless to renderers:
//!
//! * a `<metadata id="formularly-equation">` element directly inside the root
//!   `<svg>` whose text is the base64url payload (default), or
//! * a `data-formularly-equation` attribute on the root `<svg>` element.
//!
//! The rest of the SVG source is left untouched, so the picture keeps its
//! exact markup and only gains one element (or attribute).

use std::sync::OnceLock;

use regex::Regex;
use serde_json::{json, Value};

use super::b64::{b64url_decode, b64url_encode};
use crate::guard::xmlsafe::{local_name, parse_xml};

pub const METADATA_ID: &str = "formularly-equation";
pub const ATTR: &str = "data-formularly-equation";
pub const COMMENT_PREFIX: &str = "formularly-equation:";

fn metadata_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r#"(?is)<metadata\b[^>]*\bid\s*=\s*["']formularly-equation["'][^>]*>.*?</metadata\s*>"#).unwrap()
    })
}

fn metadata_empty_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r#"(?is)<metadata\b[^>]*\bid\s*=\s*["']formularly-equation["'][^>]*/>"#).unwrap()
    })
}

fn attr_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r#"(?is)\bdata-formularly-equation\s*=\s*(?:"([^"]*)"|'([^']*)')"#).unwrap()
    })
}

fn comment_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"(?s)<!--\s*formularly-equation:\s*([A-Za-z0-9_\-=+/]+)\s*-->").unwrap()
    })
}

fn to_text(svg: &[u8]) -> Result<String, String> {
    let raw = svg.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(svg);
    String::from_utf8(raw.to_vec()).map_err(|_| "SVG data must be UTF-8 text".to_string())
}

fn is_name_start(c: char) -> bool {
    c.is_ascii_alphabetic() || c == '_'
}

fn is_name_char(c: char) -> bool {
    c.is_ascii_alphanumeric() || matches!(c, '_' | ':' | '.' | '-')
}

/// Find the root element's start tag; return `(start, end, name)` byte offsets.
fn root_tag_span(text: &str) -> Result<(usize, usize, String), String> {
    let bytes = text.as_bytes();
    let n = bytes.len();
    let mut i = 0usize;
    if text.starts_with('\u{feff}') {
        i = 3;
    }
    while i < n {
        while i < n && (bytes[i] as char).is_whitespace() {
            i += 1;
        }
        if i >= n {
            break;
        }
        let rest = &text[i..];
        if rest.starts_with("<?") {
            let Some(j) = text[i + 2..].find("?>") else {
                return Err("unterminated XML declaration".to_string());
            };
            i = i + 2 + j + 2;
            continue;
        }
        if rest.starts_with("<!--") {
            let Some(j) = text[i + 4..].find("-->") else {
                return Err("unterminated XML comment".to_string());
            };
            i = i + 4 + j + 3;
            continue;
        }
        if rest.starts_with("<!") {
            let j = i + 2;
            let mut bracket = 0i32;
            let mut quote: Option<char> = None;
            let chars: Vec<(usize, char)> = text[j..].char_indices().collect();
            let mut found = None;
            for (offset, ch) in chars {
                let pos = j + offset;
                match quote {
                    Some(q) => {
                        if ch == q {
                            quote = None;
                        }
                    }
                    None => match ch {
                        '\'' | '"' => quote = Some(ch),
                        '[' => bracket += 1,
                        ']' => bracket = (bracket - 1).max(0),
                        '>' if bracket == 0 => {
                            found = Some(pos);
                            break;
                        }
                        _ => {}
                    },
                }
            }
            let Some(end) = found else {
                return Err("unterminated XML declaration".to_string());
            };
            i = end + 1;
            continue;
        }
        if rest.starts_with('<') {
            let mut chars = rest[1..].char_indices();
            let Some((_, first)) = chars.next() else {
                return Err("not an XML element".to_string());
            };
            if !is_name_start(first) {
                return Err("not an XML element".to_string());
            }
            let mut name_end = 1 + first.len_utf8();
            for (offset, ch) in chars {
                let _ = offset;
                if is_name_char(ch) {
                    name_end += ch.len_utf8();
                } else {
                    break;
                }
            }
            let name = rest[1..name_end].to_string();
            let j = i + name_end;
            let mut quote: Option<char> = None;
            let mut found = None;
            for (offset, ch) in text[j..].char_indices() {
                let pos = j + offset;
                match quote {
                    Some(q) => {
                        if ch == q {
                            quote = None;
                        }
                    }
                    None => match ch {
                        '\'' | '"' => quote = Some(ch),
                        '>' => {
                            found = Some(pos);
                            break;
                        }
                        _ => {}
                    },
                }
            }
            let Some(end) = found else {
                return Err("unterminated root element".to_string());
            };
            return Ok((i, end + 1, name));
        }
        return Err("not an SVG document".to_string());
    }
    Err("empty SVG document".to_string())
}

fn replace_first_attr(body: &str, token: &str) -> String {
    let replacement = format!("{}=\"{}\"", ATTR, token);
    if let Some(m) = attr_re().find(body) {
        return format!("{}{}{}", &body[..m.start()], replacement, &body[m.end()..]);
    }
    format!("{}{} {}=\"{}\"", body, "", ATTR, token).replace("  ", " ")
}

/// Return UTF-8 SVG bytes carrying `payload_json`.
pub fn attach_svg_payload(svg: &[u8], payload_json: &[u8], mode: &str) -> Result<Vec<u8>, String> {
    let text = to_text(svg)?;
    let (start, end, name) = root_tag_span(&text)?;
    if local_name(&name).to_lowercase() != "svg" {
        return Err(format!("root element is <{}>, not <svg>", name));
    }
    let token = b64url_encode(payload_json);
    if mode == "attr" {
        let root_tag = &text[start..end];
        let (mut body, closing) = if root_tag.ends_with("/>") {
            (root_tag[..root_tag.len() - 2].to_string(), "/>")
        } else {
            (root_tag[..root_tag.len() - 1].to_string(), ">")
        };
        if attr_re().is_match(&body) {
            body = replace_first_attr(&body, &token);
        } else {
            body = format!("{} {}=\"{}\"", body.trim_end(), ATTR, token);
        }
        let out = format!("{}{}{}{}", &text[..start], body, closing, &text[end..]);
        return Ok(out.into_bytes());
    }
    if mode != "metadata" {
        return Err("mode must be 'metadata' or 'attr'".to_string());
    }
    let element = format!("<metadata id=\"{}\">{}</metadata>", METADATA_ID, token);
    let root_tag = &text[start..end];
    if root_tag.trim_end().ends_with("/>") {
        let trimmed = root_tag.trim_end();
        let head = format!("{}>", &trimmed[..trimmed.len() - 2].trim_end());
        let out = format!("{}{}{}</{}>{}", &text[..start], head, element, name, &text[end..]);
        return Ok(out.into_bytes());
    }
    let tail = &text[end..];
    if let Some(m) = metadata_re().find(tail) {
        let new_tail = format!("{}{}{}", &tail[..m.start()], element, &tail[m.end()..]);
        return Ok(format!("{}{}", &text[..end], new_tail).into_bytes());
    }
    if let Some(m) = metadata_empty_re().find(tail) {
        if !tail[..m.start()].contains('<') {
            let new_tail = format!("{}{}{}", &tail[..m.start()], element, &tail[m.end()..]);
            return Ok(format!("{}{}", &text[..end], new_tail).into_bytes());
        }
    }
    Ok(format!("{}{}{}", &text[..end], element, tail).into_bytes())
}

fn decode_token(text: &str) -> Option<Vec<u8>> {
    let token = text.trim();
    if token.is_empty() {
        return None;
    }
    if token.starts_with('{') {
        return Some(token.as_bytes().to_vec());
    }
    b64url_decode(token).ok()
}

fn attr_value<'a>(m: &'a regex::Captures<'_>) -> Option<&'a str> {
    m.get(1).or_else(|| m.get(2)).map(|g| g.as_str())
}

/// Recover payload JSON bytes from SVG metadata, root attribute or comment.
pub fn extract_svg_payload(svg: &[u8], mode: &str) -> Option<Vec<u8>> {
    let text = to_text(svg).ok()?;
    if let Ok(root) = parse_xml(text.as_bytes(), None) {
        if mode == "any" || mode == "metadata" {
            for element in root.iter() {
                if local_name(&element.tag).to_lowercase() != "metadata" {
                    continue;
                }
                if element.attrs.get("id").map(|v| v.as_str()) == Some(METADATA_ID) {
                    if let Some(data) = decode_token(&element.text) {
                        return Some(data);
                    }
                }
            }
        }
        if mode == "any" || mode == "attr" {
            if let Some(candidate) = root.attrs.get(ATTR) {
                if let Some(data) = decode_token(candidate) {
                    return Some(data);
                }
            }
        }
        if mode == "any" || mode == "comment" {
            if let Some(svg_pos) = text.find("<svg") {
                let before = &text[..svg_pos];
                if let Some(caps) = comment_re().captures(before) {
                    if let Some(data) = decode_token(caps.get(1).map(|m| m.as_str()).unwrap_or("")) {
                        return Some(data);
                    }
                }
            }
        }
    }
    // Lenient fallback for SVG fragments that are not strict XML.
    if mode == "any" || mode == "metadata" {
        if let Some(m) = metadata_re().find(&text) {
            let matched = m.as_str();
            let open_end = matched.find('>').map(|i| i + 1).unwrap_or(0);
            let inner = &matched[open_end..];
            let inner = inner.trim_end();
            let inner = inner
                .strip_suffix("</metadata>")
                .or_else(|| inner.strip_suffix("</metadata >"))
                .unwrap_or(inner);
            if let Some(data) = decode_token(inner) {
                return Some(data);
            }
        }
    }
    if mode == "any" || mode == "attr" {
        if let Some(caps) = attr_re().captures(&text) {
            if let Some(value) = attr_value(&caps) {
                if let Some(data) = decode_token(value) {
                    return Some(data);
                }
            }
        }
    }
    if mode == "any" || mode == "comment" {
        if let Some(caps) = comment_re().captures(&text) {
            if let Some(data) = decode_token(caps.get(1).map(|m| m.as_str()).unwrap_or("")) {
                return Some(data);
            }
        }
    }
    None
}

fn dimension_re(key: &str) -> Regex {
    Regex::new(&format!(r#"(?i)\b{}\s*=\s*["']\s*([0-9.]+)\s*([a-z%]*)\s*["']"#, key)).unwrap()
}

/// Read width/height (number + unit) and viewBox from the root element.
pub fn svg_dimensions(svg: &[u8]) -> Result<Value, String> {
    let text = to_text(svg)?;
    let (start, end, _) = root_tag_span(&text)?;
    let root_tag = &text[start..end];
    let mut out = serde_json::Map::new();
    for key in ["width", "height"] {
        if let Some(caps) = dimension_re(key).captures(root_tag) {
            let raw = caps.get(1).unwrap().as_str();
            if let Ok(value) = raw.parse::<f64>() {
                if value.fract() == 0.0 && value.abs() < 1e15 {
                    out.insert(key.to_string(), json!(value as i64));
                } else {
                    out.insert(key.to_string(), json!(value));
                }
            }
            let unit = caps.get(2).map(|m| m.as_str().to_lowercase()).unwrap_or_default();
            if !unit.is_empty() {
                out.insert(format!("{}_unit", key), json!(unit));
            }
        }
    }
    let viewbox_re = Regex::new(r#"(?i)\bviewBox\s*=\s*["']([^"']*)["']"#).unwrap();
    if let Some(caps) = viewbox_re.captures(root_tag) {
        let body = caps.get(1).unwrap().as_str();
        let parts: Vec<&str> = body.split(|c: char| c.is_whitespace() || c == ',').filter(|p| !p.is_empty()).collect();
        let mut numbers = Vec::new();
        let mut ok = true;
        for part in parts {
            match part.parse::<f64>() {
                Ok(value) => numbers.push(json!(value)),
                Err(_) => {
                    ok = false;
                    break;
                }
            }
        }
        if ok && !numbers.is_empty() {
            out.insert("viewBox".to_string(), Value::Array(numbers));
        }
    }
    Ok(Value::Object(out))
}

/// Remove the carrier metadata/attribute/comment from an SVG.
pub fn strip_svg_payload(svg: &[u8]) -> Result<Vec<u8>, String> {
    let text = to_text(svg)?;
    let text = metadata_re().replace_all(&text, "");
    let text = metadata_empty_re().replace_all(&text, "");
    let attr_pattern = Regex::new(r#"(?is)\s*\bdata-formularly-equation\s*=\s*(?:"[^"]*"|'[^']*')"#).unwrap();
    let text = attr_pattern.replace_all(&text, "");
    let text = comment_re().replace_all(&text, "");
    Ok(text.as_bytes().to_vec())
}

#[cfg(test)]
mod tests {
    use super::*;

    const OPEN: &str = "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 10 10\">";

    fn svg(inner: &str) -> Vec<u8> {
        format!("{}{}</svg>", OPEN, inner).into_bytes()
    }

    #[test]
    fn attach_extract_and_strip_metadata() {
        let original = svg("<path d=\"M0 0 L10 10\"/>");
        let payload = br#"{"format":"formularly-equation","version":1}"#;
        let attached = attach_svg_payload(&original, payload, "metadata").unwrap();
        let text = String::from_utf8(attached.clone()).unwrap();
        assert!(text.contains("<metadata id=\"formularly-equation\">"));
        assert!(text.contains("<path d=\"M0 0 L10 10\"/>"));
        assert_eq!(extract_svg_payload(&attached, "any").unwrap(), payload.to_vec());
        assert_eq!(extract_svg_payload(&attached, "metadata").unwrap(), payload.to_vec());
        // Attaching twice replaces the carrier.
        let other = br#"{"second":true}"#;
        let replaced = attach_svg_payload(&attached, other, "metadata").unwrap();
        assert_eq!(extract_svg_payload(&replaced, "any").unwrap(), other.to_vec());
        assert_eq!(String::from_utf8(replaced.clone()).unwrap().matches("<metadata").count(), 1);
        // Stripping restores the original bytes.
        assert_eq!(strip_svg_payload(&replaced).unwrap(), original);
    }

    #[test]
    fn attribute_mode_and_self_closing_root() {
        let original = svg("<path/>");
        let payload = b"{\"a\":1}";
        let attached = attach_svg_payload(&original, payload, "attr").unwrap();
        let text = String::from_utf8(attached.clone()).unwrap();
        assert!(text.contains("data-formularly-equation=\""));
        assert_eq!(extract_svg_payload(&attached, "attr").unwrap(), payload.to_vec());
        assert_eq!(strip_svg_payload(&attached).unwrap(), original);
        // Replacing an existing attribute keeps a single carrier.
        let replaced = attach_svg_payload(&attached, b"{\"b\":2}", "attr").unwrap();
        let text = String::from_utf8(replaced.clone()).unwrap();
        assert_eq!(text.matches("data-formularly-equation").count(), 1);
        assert_eq!(extract_svg_payload(&replaced, "any").unwrap(), b"{\"b\":2}".to_vec());
        // Self-closing root gains a metadata child and a closing tag.
        let self_closing = b"<svg xmlns=\"http://www.w3.org/2000/svg\"/>".to_vec();
        let attached = attach_svg_payload(&self_closing, payload, "metadata").unwrap();
        let text = String::from_utf8(attached.clone()).unwrap();
        assert!(text.starts_with("<svg xmlns=\"http://www.w3.org/2000/svg\"><metadata"));
        assert!(text.ends_with("</svg>"));
        assert_eq!(extract_svg_payload(&attached, "any").unwrap(), payload.to_vec());
        assert!(attach_svg_payload(&self_closing, payload, "bogus").is_err());
    }

    #[test]
    fn comment_carrier_and_non_svg_rejected() {
        let payload = b"{\"c\":3}";
        let token = b64url_encode(payload);
        let text = format!("<!-- formularly-equation: {} --><svg xmlns=\"http://www.w3.org/2000/svg\"/>", token);
        assert_eq!(extract_svg_payload(text.as_bytes(), "any").unwrap(), payload.to_vec());
        assert_eq!(extract_svg_payload(text.as_bytes(), "comment").unwrap(), payload.to_vec());
        assert!(extract_svg_payload(text.as_bytes(), "attr").is_none());
        assert!(attach_svg_payload(b"<html><body/></html>", payload, "metadata").is_err());
        assert!(attach_svg_payload(b"not xml", payload, "metadata").is_err());
        // Lenient fallback for fragments that are not strict XML.
        let fragment = format!("<metadata id=\"formularly-equation\">{}</metadata>", token);
        assert_eq!(extract_svg_payload(fragment.as_bytes(), "metadata").unwrap(), payload.to_vec());
    }

    #[test]
    fn root_scan_handles_declarations_comments_and_quotes() {
        let svg_doc = "<?xml version=\"1.0\"?><!-- note --><svg xmlns=\"http://www.w3.org/2000/svg\" data-x=\">\"><path/></svg>";
        let payload = b"{\"d\":4}";
        let attached = attach_svg_payload(svg_doc.as_bytes(), payload, "metadata").unwrap();
        let text = String::from_utf8(attached.clone()).unwrap();
        assert!(text.contains("<metadata id=\"formularly-equation\">"));
        assert_eq!(extract_svg_payload(&attached, "any").unwrap(), payload.to_vec());
        assert_eq!(strip_svg_payload(&attached).unwrap(), svg_doc.as_bytes());
    }

    #[test]
    fn dimensions_are_read_from_the_root() {
        let doc = b"<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"96.3pt\" height=\"35\" viewBox=\"0 0 96.3 35\"><path/></svg>";
        let dims = svg_dimensions(doc).unwrap();
        assert_eq!(dims["width"], 96.3);
        assert_eq!(dims["width_unit"], "pt");
        assert_eq!(dims["height"], 35);
        assert_eq!(dims["viewBox"], json!([0.0, 0.0, 96.3, 35.0]));
        assert!(svg_dimensions(b"nope").is_err());
    }
}
