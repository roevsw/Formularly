//! Lossless payload embedding in the SVG picture.
//!
//! The vector picture is drawn by Formularly and stays editable in any SVG
//! viewer; the equation JSON rides along in a `<metadata>` element with the
//! id `formularly-equation`, mirrored in `data-formularly-*` attributes on
//! the root so a copied picture can be turned back into an equation without
//! the package copy.

use serde_json::Value;

use crate::pipeline::canonical::canonical_json;
use crate::pipeline::error::{PictureError, Result};
use crate::pipeline::payload::{validate_payload_value, PicturePayload, SVG_METADATA_ID};

/// Escape text placed inside an XML element.
pub fn xml_escape_text(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
}

/// Escape text placed inside a double-quoted XML attribute.
pub fn xml_escape_attr(text: &str) -> String {
    xml_escape_text(text)
        .replace('"', "&quot;")
        .replace('\'', "&apos;")
}

/// Decode the five predefined XML entities and numeric character references.
pub fn xml_unescape(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(position) = rest.find('&') {
        out.push_str(&rest[..position]);
        rest = &rest[position..];
        if let Some(semi) = rest.find(';') {
            let entity = &rest[1..semi];
            let decoded = match entity {
                "lt" => Some('<'),
                "gt" => Some('>'),
                "quot" => Some('"'),
                "apos" => Some('\''),
                "amp" => Some('&'),
                _ if entity.starts_with("#x") || entity.starts_with("#X") => {
                    u32::from_str_radix(&entity[2..], 16)
                        .ok()
                        .and_then(char::from_u32)
                }
                _ if entity.starts_with('#') => entity[1..]
                    .parse::<u32>()
                    .ok()
                    .and_then(char::from_u32),
                _ => None,
            };
            if let Some(ch) = decoded {
                out.push(ch);
                rest = &rest[semi + 1..];
                continue;
            }
        }
        out.push('&');
        rest = &rest[1..];
    }
    out.push_str(rest);
    out
}

/// Locate the `<svg ...>` opening tag and return its byte span.
fn find_svg_open_tag(svg: &str) -> Option<(usize, usize)> {
    let lower = svg.to_ascii_lowercase();
    let bytes = lower.as_bytes();
    let mut index = 0usize;
    while index + 4 <= bytes.len() {
        if &bytes[index..index + 4] == b"<svg" {
            let next = bytes.get(index + 4).copied();
            if matches!(
                next,
                Some(b' ') | Some(b'\t') | Some(b'\n') | Some(b'\r') | Some(b'>') | Some(b'/')
            ) {
                if let Some(rel) = svg[index..].find('>') {
                    return Some((index, index + rel + 1));
                }
            }
        }
        index += 1;
    }
    None
}

/// Read one attribute value from an opening tag (case-insensitive name).
pub fn attr_value(tag: &str, name: &str) -> Option<String> {
    let bytes = tag.as_bytes();
    let name_bytes = name.as_bytes();
    let mut index = 0usize;
    while index + name_bytes.len() <= bytes.len() {
        let matched = bytes[index..index + name_bytes.len()].eq_ignore_ascii_case(name_bytes)
            && (index == 0 || bytes[index - 1].is_ascii_whitespace());
        if matched {
            let mut cursor = index + name_bytes.len();
            while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
                cursor += 1;
            }
            if cursor < bytes.len() && bytes[cursor] == b'=' {
                cursor += 1;
                while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
                    cursor += 1;
                }
                if cursor < bytes.len() && (bytes[cursor] == b'"' || bytes[cursor] == b'\'') {
                    let quote = bytes[cursor];
                    let start = cursor + 1;
                    let mut end = start;
                    while end < bytes.len() && bytes[end] != quote {
                        end += 1;
                    }
                    if end < bytes.len() {
                        return Some(xml_unescape(&tag[start..end]));
                    }
                }
            }
        }
        index += 1;
    }
    None
}

fn remove_attr_from_tag(tag: &str, name: &str) -> String {
    let mut result = tag.to_string();
    loop {
        let lower = result.to_ascii_lowercase();
        let bytes = lower.as_bytes();
        let wanted = name.as_bytes();
        let mut found: Option<(usize, usize)> = None;
        let mut index = 0usize;
        while index + wanted.len() <= bytes.len() {
            if &bytes[index..index + wanted.len()] == wanted
                && (index == 0 || bytes[index - 1].is_ascii_whitespace())
            {
                let mut cursor = index + wanted.len();
                while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
                    cursor += 1;
                }
                if cursor < bytes.len() && bytes[cursor] == b'=' {
                    cursor += 1;
                    while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
                        cursor += 1;
                    }
                    if cursor < bytes.len()
                        && (bytes[cursor] == b'"' || bytes[cursor] == b'\'')
                    {
                        let quote = bytes[cursor];
                        let mut end = cursor + 1;
                        while end < bytes.len() && bytes[end] != quote {
                            end += 1;
                        }
                        if end < bytes.len() {
                            found = Some((index, end + 1));
                            break;
                        }
                    }
                }
            }
            index += 1;
        }
        match found {
            Some((start, end)) => {
                let mut cut = start;
                while cut > 0 && result.as_bytes()[cut - 1].is_ascii_whitespace() {
                    cut -= 1;
                }
                result = format!("{}{}", &result[..cut], &result[end..]);
            }
            None => break,
        }
    }
    result
}

fn set_root_attributes(svg: &str, attrs: &[(&str, String)]) -> Result<String> {
    let (start, end) =
        find_svg_open_tag(svg).ok_or_else(|| PictureError::svg("not an SVG document (no <svg> root)"))?;
    let mut tag = svg[start..end].to_string();
    for (name, _) in attrs {
        tag = remove_attr_from_tag(&tag, name);
    }
    let insert_at = if tag.trim_end().ends_with("/>") {
        tag.rfind("/>").unwrap_or(tag.len() - 2)
    } else {
        tag.rfind('>').unwrap_or(tag.len() - 1)
    };
    let mut addition = String::new();
    for (name, value) in attrs {
        addition.push(' ');
        addition.push_str(name);
        addition.push_str("=\"");
        addition.push_str(&xml_escape_attr(value));
        addition.push('"');
    }
    tag.insert_str(insert_at, &addition);
    Ok(format!("{}{}{}", &svg[..start], tag, &svg[end..]))
}

struct MetadataBlock {
    start: usize,
    end: usize,
    open_tag: String,
    inner: Option<String>,
}

fn metadata_blocks(svg: &str) -> Vec<MetadataBlock> {
    let lower = svg.to_ascii_lowercase();
    let bytes = lower.as_bytes();
    let mut blocks = Vec::new();
    let mut index = 0usize;
    while index + 9 <= bytes.len() {
        if &bytes[index..index + 9] == b"<metadata" {
            let next = bytes.get(index + 9).copied();
            if matches!(
                next,
                Some(b' ') | Some(b'\t') | Some(b'\n') | Some(b'\r') | Some(b'>') | Some(b'/')
            ) {
                if let Some(rel) = svg[index..].find('>') {
                    let gt = index + rel;
                    let open_tag = svg[index..=gt].to_string();
                    if open_tag.trim_end().ends_with("/>") {
                        blocks.push(MetadataBlock {
                            start: index,
                            end: gt + 1,
                            open_tag,
                            inner: None,
                        });
                        index = gt + 1;
                        continue;
                    }
                    if let Some(close_rel) = lower[gt + 1..].find("</metadata>") {
                        let close_start = gt + 1 + close_rel;
                        let end = close_start + "</metadata>".len();
                        let inner = svg[gt + 1..close_start].to_string();
                        blocks.push(MetadataBlock {
                            start: index,
                            end,
                            open_tag,
                            inner: Some(inner),
                        });
                        index = end;
                        continue;
                    }
                }
            }
        }
        index += 1;
    }
    blocks
}

fn metadata_element(payload_json: &str) -> String {
    format!(
        "<metadata id=\"{SVG_METADATA_ID}\" data-format=\"{}\">{}</metadata>",
        crate::pipeline::payload::PICTURE_FORMAT,
        xml_escape_text(payload_json)
    )
}

/// Insert or replace the Formularly payload metadata in an SVG document.
///
/// The drawing itself is left byte-for-byte untouched; only the `<metadata>`
/// element and the three `data-formularly-*` root attributes change.
pub fn embed_value_in_svg(svg: &str, payload: &Value, verify_hash: bool) -> Result<Vec<u8>> {
    validate_payload_value(payload, verify_hash, false)?;
    let map = payload
        .as_object()
        .ok_or_else(|| PictureError::payload("payload must be a JSON object"))?;
    let id = map
        .get("id")
        .and_then(Value::as_str)
        .ok_or_else(|| PictureError::payload("invalid equation id"))?;
    let rev = map
        .get("rev")
        .and_then(Value::as_u64)
        .ok_or_else(|| PictureError::payload("rev must be a positive integer"))?;
    let kind = map.get("kind").and_then(Value::as_str).unwrap_or("display");
    let payload_json = canonical_json(payload)?;
    let element = metadata_element(&payload_json);

    let mut out = svg.to_string();
    let existing = metadata_blocks(&out)
        .into_iter()
        .find(|block| attr_value(&block.open_tag, "id").as_deref() == Some(SVG_METADATA_ID));
    if let Some(block) = existing {
        out = format!("{}{}{}", &out[..block.start], element, &out[block.end..]);
    } else if let Some((start, end)) = find_svg_open_tag(&out) {
        let tag = out[start..end].to_string();
        if tag.trim_end().ends_with("/>") {
            let mut open = tag.trim_end().to_string();
            open.truncate(open.len() - 2);
            let open = format!("{}>", open.trim_end());
            out = format!("{}{}{}{}</svg>", &out[..start], open, element, &out[end..]);
            out = set_root_attributes(
                &out,
                &[
                    ("data-formularly-id", id.to_string()),
                    ("data-formularly-rev", rev.to_string()),
                    ("data-formularly-kind", kind.to_string()),
                ],
            )?;
            return Ok(out.into_bytes());
        } else {
            let lower = out.to_ascii_lowercase();
            let insert_at = if let Some(index) = lower.find("</desc>") {
                Some(index + "</desc>".len())
            } else if let Some(index) = lower.find("</title>") {
                Some(index + "</title>".len())
            } else {
                Some(end)
            };
            let insert_at = insert_at
                .ok_or_else(|| PictureError::svg("not an SVG document (no <svg> root)"))?;
            out.insert_str(insert_at, &element);
        }
    } else {
        let lower = out.to_ascii_lowercase();
        let insert_at = if let Some(index) = lower.find("</desc>") {
            Some(index + "</desc>".len())
        } else if let Some(index) = lower.find("</title>") {
            Some(index + "</title>".len())
        } else {
            find_svg_open_tag(&out).map(|(_, end)| end)
        };
        let insert_at =
            insert_at.ok_or_else(|| PictureError::svg("not an SVG document (no <svg> root)"))?;
        out.insert_str(insert_at, &element);
    }
    out = set_root_attributes(
        &out,
        &[
            ("data-formularly-id", id.to_string()),
            ("data-formularly-rev", rev.to_string()),
            ("data-formularly-kind", kind.to_string()),
        ],
    )?;
    Ok(out.into_bytes())
}

/// Insert or replace the payload metadata for a parsed payload.
pub fn embed_payload_in_svg(svg: &str, payload: &PicturePayload) -> Result<Vec<u8>> {
    let value = payload.to_value()?;
    embed_value_in_svg(svg, &value, true)
}

/// Extract and validate the Formularly payload from an SVG document.
pub fn payload_from_svg_str(
    svg: &str,
    verify_hash: bool,
    require_ast: bool,
) -> Result<PicturePayload> {
    let blocks = metadata_blocks(svg);
    let mut candidates: Vec<&MetadataBlock> = blocks
        .iter()
        .filter(|block| attr_value(&block.open_tag, "id").as_deref() == Some(SVG_METADATA_ID))
        .collect();
    for block in &blocks {
        if attr_value(&block.open_tag, "id").as_deref() != Some(SVG_METADATA_ID) {
            candidates.push(block);
        }
    }
    let mut found: Option<Value> = None;
    for block in candidates {
        let Some(inner) = &block.inner else { continue };
        let mut text = inner.trim().to_string();
        if text.starts_with("<![CDATA[") && text.ends_with("]]>") {
            text = text[9..text.len() - 3].to_string();
        }
        let text = xml_unescape(&text);
        let trimmed = text.trim();
        if !trimmed.starts_with('{') {
            continue;
        }
        let Ok(value) = serde_json::from_str::<Value>(trimmed) else {
            continue;
        };
        if value.get("schema").and_then(Value::as_str) == Some(crate::pipeline::payload::SCHEMA_ID) {
            found = Some(value);
            break;
        }
    }
    let value = found.ok_or_else(|| PictureError::payload("SVG carries no Formularly equation payload"))?;
    let payload = PicturePayload::from_value(&value, verify_hash, require_ast)?;
    if let Some((start, end)) = find_svg_open_tag(svg) {
        let tag = &svg[start..end];
        if let Some(root_id) = attr_value(tag, "data-formularly-id") {
            if !root_id.is_empty() && root_id != payload.id {
                return Err(PictureError::payload(
                    "SVG data-formularly-id disagrees with metadata payload",
                ));
            }
        }
        if let Some(root_rev) = attr_value(tag, "data-formularly-rev") {
            if !root_rev.is_empty() {
                let parsed = root_rev
                    .parse::<u32>()
                    .map_err(|_| PictureError::payload("invalid data-formularly-rev attribute"))?;
                if parsed != payload.rev {
                    return Err(PictureError::payload(
                        "SVG data-formularly-rev disagrees with metadata payload",
                    ));
                }
            }
        }
    }
    Ok(payload)
}

/// Extract and validate the Formularly payload from SVG bytes.
pub fn payload_from_svg(svg: &[u8], verify_hash: bool, require_ast: bool) -> Result<PicturePayload> {
    let text = std::str::from_utf8(svg)
        .map_err(|error| PictureError::svg(format!("SVG is not UTF-8: {error}")))?;
    payload_from_svg_str(text, verify_hash, require_ast)
}

fn parse_length_pt(text: &str) -> Option<f64> {
    let text = text.trim();
    if text.is_empty() {
        return None;
    }
    let split = text
        .find(|c: char| !(c.is_ascii_digit() || c == '.' || c == '-' || c == '+' || c == 'e' || c == 'E'))
        .unwrap_or(text.len());
    let (number_part, unit) = text.split_at(split);
    let value: f64 = number_part.trim().parse().ok()?;
    if !value.is_finite() {
        return None;
    }
    let factor = match unit.trim().to_ascii_lowercase().as_str() {
        "" | "pt" => 1.0,
        "px" => 0.75,
        "mm" => 72.0 / 25.4,
        "cm" => 72.0 / 2.54,
        "in" => 72.0,
        _ => return None,
    };
    Some(value * factor)
}

/// Read the width/height attributes of an SVG root in points.
///
/// Unitless numbers are points (the convention of Formularly SVG pictures);
/// `px` converts at 96 dpi (1 px = 0.75 pt) and `pt`, `mm`, `cm` and `in`
/// convert directly.  When the root has no usable size the `viewBox` extent
/// is used.
pub fn svg_size_pt(svg: &str) -> Result<(f64, f64)> {
    let (start, end) =
        find_svg_open_tag(svg).ok_or_else(|| PictureError::svg("not an SVG document (no <svg> root)"))?;
    let tag = &svg[start..end];
    let width = attr_value(tag, "width").and_then(|text| parse_length_pt(&text));
    let height = attr_value(tag, "height").and_then(|text| parse_length_pt(&text));
    if let (Some(width), Some(height)) = (width, height) {
        return Ok((width, height));
    }
    if let Some(view_box) = attr_value(tag, "viewBox") {
        let parts: Vec<&str> = view_box
            .split(|c: char| c.is_whitespace() || c == ',')
            .filter(|part| !part.is_empty())
            .collect();
        if parts.len() == 4 {
            let w: f64 = parts[2].parse().map_err(|_| PictureError::svg("invalid viewBox"))?;
            let h: f64 = parts[3].parse().map_err(|_| PictureError::svg("invalid viewBox"))?;
            return Ok((w, h));
        }
    }
    Err(PictureError::svg(
        "SVG width/height attributes are missing or invalid",
    ))
}

/// Size and baseline information read from an SVG document.
#[derive(Clone, Debug, PartialEq)]
pub struct SvgGeometry {
    pub width_pt: f64,
    pub height_pt: f64,
    pub depth_pt: Option<f64>,
    pub baseline_from_top_pt: Option<f64>,
    pub font_size_pt: Option<f64>,
    pub dpi: Option<u32>,
}

/// Read geometry from an SVG picture: the sealed payload render record first,
/// then a loose `<metadata>` JSON block, then the root width/height.
pub fn svg_geometry(svg: &str) -> Result<SvgGeometry> {
    if let Ok(payload) = payload_from_svg_str(svg, false, false) {
        let metrics = payload.metrics()?;
        return Ok(SvgGeometry {
            width_pt: metrics.width_pt,
            height_pt: metrics.height_pt,
            depth_pt: Some(metrics.depth_pt),
            baseline_from_top_pt: Some(metrics.baseline_from_top_pt()),
            font_size_pt: Some(metrics.font_size_pt),
            dpi: Some(metrics.dpi),
        });
    }
    for block in metadata_blocks(svg) {
        let Some(inner) = &block.inner else { continue };
        let text = xml_unescape(inner.trim());
        let Ok(value) = serde_json::from_str::<Value>(text.trim()) else {
            continue;
        };
        let width = value.get("width_pt").and_then(Value::as_f64);
        let height = value.get("height_pt").and_then(Value::as_f64);
        if let (Some(width), Some(height)) = (width, height) {
            let depth = value
                .get("depth_pt")
                .or_else(|| value.get("descent_pt"))
                .and_then(Value::as_f64);
            let baseline = value
                .get("baseline_pt")
                .or_else(|| value.get("ascent_pt"))
                .and_then(Value::as_f64)
                .or_else(|| {
                    value
                        .get("baseline_from_top_pt")
                        .and_then(Value::as_f64)
                })
                .or_else(|| depth.map(|d| height - d));
            return Ok(SvgGeometry {
                width_pt: width,
                height_pt: height,
                depth_pt: depth,
                baseline_from_top_pt: baseline,
                font_size_pt: value.get("font_size_pt").and_then(Value::as_f64),
                dpi: value
                    .get("dpi")
                    .and_then(Value::as_u64)
                    .map(|v| v as u32),
            });
        }
    }
    let (width_pt, height_pt) = svg_size_pt(svg)?;
    Ok(SvgGeometry {
        width_pt,
        height_pt,
        depth_pt: None,
        baseline_from_top_pt: None,
        font_size_pt: None,
        dpi: None,
    })
}

/// Distance from the top edge down to the maths baseline, when known.
pub fn svg_baseline_pt(svg: &str) -> Result<Option<f64>> {
    Ok(svg_geometry(svg)?.baseline_from_top_pt)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn escape_and_unescape_roundtrip() {
        let raw = r#"{"latex":"a < b & c > d \"quoted\""}"#;
        let escaped = xml_escape_text(raw);
        assert!(!escaped.contains('<'));
        assert_eq!(xml_unescape(&escaped), raw);
        assert_eq!(xml_unescape("&#x3C;&#62;&amp;&quot;&apos;"), "<>&\"'");
        assert_eq!(xml_escape_attr("a \"b\" 'c'"), "a &quot;b&quot; &apos;c&apos;");
    }

    #[test]
    fn root_attributes_can_be_read_and_replaced() {
        let svg = r#"<svg xmlns="http://www.w3.org/2000/svg" width="10pt" height="5pt" data-formularly-id="old"><g/></svg>"#;
        let out = set_root_attributes(svg, &[("data-formularly-id", "eq_NEW".into())]).unwrap();
        assert!(out.contains(r#"data-formularly-id="eq_NEW""#));
        assert!(!out.contains("old"));
        assert_eq!(attr_value(&out[..out.find('>').unwrap() + 1], "width").as_deref(), Some("10pt"));
        let again = set_root_attributes(&out, &[("data-formularly-id", "eq_NEW".into())]).unwrap();
        assert_eq!(out, again);
    }

    #[test]
    fn size_parsing_handles_units_and_viewbox() {
        assert_eq!(
            svg_size_pt(r#"<svg width="96pt" height="35pt"></svg>"#).unwrap(),
            (96.0, 35.0)
        );
        assert_eq!(
            svg_size_pt(r#"<svg width="96px" height="48px"></svg>"#).unwrap(),
            (72.0, 36.0)
        );
        assert_eq!(
            svg_size_pt(r#"<svg width="25.4mm" height="1in"></svg>"#).unwrap(),
            (72.0, 72.0)
        );
        assert_eq!(
            svg_size_pt(r#"<svg viewBox="0 0 120 40"></svg>"#).unwrap(),
            (120.0, 40.0)
        );
        assert!(svg_size_pt("<div/>").is_err());
    }

    #[test]
    fn metadata_is_inserted_after_desc_and_kept_idempotent() {
        let svg = r#"<svg xmlns="http://www.w3.org/2000/svg" width="10pt" height="5pt"><title>T</title><desc>D</desc><g><rect width="1" height="1"/></g></svg>"#;
        let payload = crate::pipeline::payload::PicturePayload::from_record(
            &serde_json::json!({"id": "eq_SVG000000001", "ast": {"type": "math"}}),
            &crate::pipeline::metrics::RenderMetrics::from_box(
                10.0,
                4.0,
                2.0,
                &crate::pipeline::metrics::MetricsOptions {
                    font_size_pt: 1.0,
                    ..crate::pipeline::metrics::MetricsOptions::default()
                },
            )
            .unwrap(),
            None,
        )
        .unwrap();
        let first = embed_payload_in_svg(svg, &payload).unwrap();
        let text = String::from_utf8(first.clone()).unwrap();
        assert!(text.contains(r#"<metadata id="formularly-equation" data-format="formularly-equation">"#));
        assert!(text.find("<metadata").unwrap() < text.find("<g>").unwrap());
        assert!(text.contains(r#"data-formularly-id="eq_SVG000000001""#));
        let second = embed_payload_in_svg(&text, &payload).unwrap();
        assert_eq!(first, second);
        let back = payload_from_svg(&first, true, false).unwrap();
        assert_eq!(back.id, payload.id);
        assert_eq!(back.sha256, payload.sha256);
    }
}
