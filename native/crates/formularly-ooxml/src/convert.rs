//! Legacy OMML to Formularly own-equation conversion.
//!
//! One equation becomes a complete `formularly-equation` payload: normalised
//! AST, LaTeX, canonical JSON and the four content hashes.  A package-level
//! helper runs the conversion over every legacy equation found by
//! [`crate::scan`], optionally preferring the AST stored in the document's
//! customXml store while still applying the grouping and chemistry clean-up.

use std::collections::BTreeMap;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::ast::*;
use crate::canonical::{canonical_json, compute_hashes, verify_payload_hashes};
use crate::chem::wrap_chemistry;
use crate::error::ConvertError;
use crate::latex::to_latex;
use crate::omml::{collapse_function_runs, omml_xml_to_ast_children};
use crate::scan::{scan_package, LegacyEquation, StoreRecord};

pub const PAYLOAD_FORMAT: &str = "formularly-equation";
pub const PAYLOAD_VERSION: i64 = 1;
pub const ID_ALPHABET: &[u8] = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";

const OMML_NS_DECLS: &str = concat!(
    "xmlns:m=\"http://schemas.openxmlformats.org/officeDocument/2006/math\" ",
    "xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\" ",
    "xmlns:a14=\"http://schemas.microsoft.com/office/drawing/2010/main\" ",
    "xmlns:p=\"http://schemas.openxmlformats.org/presentationml/2006/main\" ",
    "xmlns:a=\"http://schemas.openxmlformats.org/drawingml/2006/main\" ",
    "xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\" ",
    "xmlns:mc=\"http://schemas.openxmlformats.org/markup-compatibility/2006\" ",
    "xmlns:v=\"urn:schemas-microsoft-com:vml\" ",
    "xmlns:o=\"urn:schemas-microsoft-com:office:office\" ",
    "xmlns:wps=\"http://schemas.microsoft.com/office/word/2010/wordprocessingShape\""
);

#[derive(Debug, Clone)]
pub struct ConvertOptions {
    /// Use the AST stored in the customXml record when one is present.
    pub prefer_stored_ast: bool,
    /// Force an equation id instead of using the record id or a content id.
    pub id: Option<String>,
    /// Force the equation kind (`display` or `inline`); otherwise the anchor
    /// kind from the document decides.
    pub kind: Option<String>,
    /// Payload `source` token.
    pub source: String,
    /// Fixed ISO-8601 timestamp for reproducible output.
    pub timestamp: Option<String>,
    /// Revision number for generated payloads.
    pub rev: i64,
    /// Layout geometry supplied by the picture pipeline (`width_pt`,
    /// `height_pt`, `depth_pt`, `font_size_pt`, derived integers).  When
    /// absent the payload has no render record yet.
    pub render: Option<Value>,
}

impl Default for ConvertOptions {
    fn default() -> Self {
        ConvertOptions {
            prefer_stored_ast: true,
            id: None,
            kind: None,
            source: "legacy-omml".to_string(),
            timestamp: None,
            rev: 1,
            render: None,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConvertedEquation {
    pub id: String,
    pub kind: String,
    pub display: bool,
    pub latex: String,
    pub ast: Value,
    pub payload: Value,
    pub payload_json: String,
    pub hashes: BTreeMap<String, String>,
    pub chemistry: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub part: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub index: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub sdt_tag: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bookmark: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub legacy_xml: Option<String>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct PackageConvertReport {
    pub format: String,
    pub converted: usize,
    pub chemistry: usize,
    pub store_records: usize,
    pub equations: Vec<ConvertedEquation>,
    pub warnings: Vec<String>,
}

/// Deterministic equation id derived from content (60 bits, Crockford base32).
pub fn derive_id(seed: &str) -> String {
    let digest = crate::canonical::sha256_hex(seed.as_bytes());
    let bytes: Vec<u8> = (0..12)
        .map(|i| u8::from_str_radix(&digest[i * 2..i * 2 + 2], 16).unwrap_or(0))
        .collect();
    let mut id = String::from("eq_");
    for b in bytes {
        id.push(ID_ALPHABET[(b & 0x1F) as usize] as char);
    }
    id
}

/// Current UTC time as ISO-8601 with second precision (`2026-01-01T00:00:00Z`).
pub fn utc_now_iso() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    format_utc(secs as i64)
}

/// Convert Unix seconds to ISO-8601 UTC (civil date algorithm by Hinnant).
pub fn format_utc(secs: i64) -> String {
    let days = secs.div_euclid(86_400);
    let rem = secs.rem_euclid(86_400);
    let hour = rem / 3600;
    let minute = (rem % 3600) / 60;
    let second = rem % 60;
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z", y, m, d, hour, minute, second)
}

fn has_chem_template(nodes: &[Value]) -> bool {
    fn walk(v: &Value) -> bool {
        match v {
            Value::Array(items) => items.iter().any(walk),
            Value::Object(map) => {
                if map.get("type").and_then(|v| v.as_str()) == Some("template")
                    && matches!(map.get("template").and_then(|v| v.as_str()), Some("chem-equation") | Some("chem-formula"))
                {
                    return true;
                }
                map.values().any(walk)
            }
            _ => false,
        }
    }
    nodes.iter().any(walk)
}

fn map_node_children(node: Value) -> Value {
    let Some(obj_opt) = node.as_object() else {
        return node;
    };
    let mut obj = obj_opt.clone();
    if let Some(Value::Array(slots)) = obj.get("slots").cloned() {
        let mapped: Vec<Value> = slots
            .into_iter()
            .map(|s| Value::Array(split_nary_bodies(s.as_array().cloned().unwrap_or_default())))
            .collect();
        obj.insert("slots".to_string(), Value::Array(mapped));
    }
    if let Some(Value::Array(children)) = obj.get("children").cloned() {
        obj.insert("children".to_string(), Value::Array(split_nary_bodies(children)));
    }
    if let Some(Value::Array(rows)) = obj.get("rows").cloned() {
        let mapped: Vec<Value> = rows
            .into_iter()
            .map(|r| {
                if let Some(arr) = r.as_array() {
                    Value::Array(split_nary_bodies(arr.clone()))
                } else if let Some(rmap) = r.as_object() {
                    let mut rmap = rmap.clone();
                    if let Some(cells) = rmap.get("cells").and_then(|c| c.as_array()).cloned() {
                        let cells: Vec<Value> = cells
                            .into_iter()
                            .map(|c| Value::Array(split_nary_bodies(c.as_array().cloned().unwrap_or_default())))
                            .collect();
                        rmap.insert("cells".to_string(), Value::Array(cells));
                    }
                    Value::Object(rmap)
                } else {
                    r
                }
            })
            .collect();
        obj.insert("rows".to_string(), Value::Array(mapped));
    }
    Value::Object(obj)
}

/// Split operator bodies in an already-built AST at top-level relations, so
/// stored ASTs with the whole right-hand side inside an integral or sum body
/// come out grouped the same way as freshly parsed OMML.
pub fn split_nary_bodies(nodes: Vec<Value>) -> Vec<Value> {
    let mut out = Vec::new();
    for node in nodes {
        let mut processed = map_node_children(node);
        let mut rest_nodes = Vec::new();
        let mut is_nary = false;
        if let Some(obj) = processed.as_object_mut() {
            if obj.get("type").and_then(|v| v.as_str()) == Some("template")
                && obj.get("template").and_then(|v| v.as_str()) == Some("nary")
            {
                is_nary = true;
                if let Some(slots) = obj.get_mut("slots").and_then(|s| s.as_array_mut()) {
                    if let Some(first) = slots.first_mut() {
                        let body_nodes = first.as_array().cloned().unwrap_or_default();
                        let (body, rest) = crate::omml::split_operator_body(body_nodes);
                        *first = Value::Array(body);
                        rest_nodes = rest;
                    }
                }
            }
        }
        out.push(processed);
        if is_nary && !rest_nodes.is_empty() {
            out.extend(split_nary_bodies(rest_nodes));
        }
    }
    out
}

fn normalise_children(children: Vec<Value>) -> Vec<Value> {
    let split = split_nary_bodies(children);
    let collapsed = collapse_function_runs(split);
    wrap_chemistry(collapsed)
}

fn build_payload(
    ast: &Value,
    latex: &str,
    id: &str,
    kind: &str,
    source: &str,
    created: &str,
    updated: &str,
    rev: i64,
    render: Option<&Value>,
) -> Value {
    let hashes = compute_hashes(ast, None, render);
    let mut payload = json!({
        "format": PAYLOAD_FORMAT,
        "version": PAYLOAD_VERSION,
        "id": id,
        "rev": rev,
        "kind": kind,
        "source": source,
        "created": created,
        "updated": updated,
        "ast": ast,
        "latex": latex,
        "hashes": Value::Object(hashes),
    });
    if let Some(r) = render {
        if let Some(obj) = payload.as_object_mut() {
            obj.insert("render".to_string(), r.clone());
        }
    }
    // The payload digest covers the payload without hashes.payload; compute it
    // on the stamped payload and insert it.
    let digest = crate::canonical::payload_hash(&payload);
    if let Some(hashes_obj) = payload.get_mut("hashes").and_then(|h| h.as_object_mut()) {
        hashes_obj.insert("payload".to_string(), Value::String(digest));
    }
    payload
}

fn hashes_map(payload: &Value) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    if let Some(obj) = payload.get("hashes").and_then(|v| v.as_object()) {
        for (k, v) in obj {
            if let Some(s) = v.as_str() {
                out.insert(k.clone(), s.to_string());
            }
        }
    }
    out
}

fn finish(
    children: Vec<Value>,
    display: bool,
    id: String,
    source: &str,
    created: &str,
    updated: &str,
    rev: i64,
    render: Option<&Value>,
    warnings: Vec<String>,
) -> ConvertedEquation {
    let ast = math_doc(children, display);
    let latex = to_latex(&ast);
    let kind = if display { "display" } else { "inline" };
    let payload = build_payload(&ast, &latex, &id, kind, source, created, updated, rev, render);
    let payload_json = canonical_json(&payload);
    let hashes = hashes_map(&payload);
    let chemistry = has_chem_template(ast.get("children").and_then(|v| v.as_array()).map(|a| a.as_slice()).unwrap_or(&[]));
    ConvertedEquation {
        id,
        kind: kind.to_string(),
        display,
        latex,
        ast,
        payload,
        payload_json,
        hashes,
        chemistry,
        part: None,
        index: None,
        sdt_tag: None,
        bookmark: None,
        legacy_xml: None,
        warnings,
    }
}

/// Convert one OMML equation (an `m:oMath`, `m:oMathPara` or wrapper element).
pub fn convert_omml(xml: &str, opts: &ConvertOptions) -> Result<ConvertedEquation, ConvertError> {
    let (children, display_from_xml) = omml_xml_to_ast_children(xml)?;
    let display = match opts.kind.as_deref() {
        Some("display") => true,
        Some("inline") => false,
        Some(other) => return Err(ConvertError::new(format!("unknown equation kind {:?}", other))),
        None => display_from_xml,
    };
    let timestamp = opts.timestamp.clone().unwrap_or_else(utc_now_iso);
    let ast_for_id = math_doc(children.clone(), display);
    let latex_for_id = to_latex(&ast_for_id);
    let id = opts
        .id
        .clone()
        .unwrap_or_else(|| derive_id(&format!("{}\n{}", canonical_json(&ast_for_id), latex_for_id)));
    Ok(finish(
        children,
        display,
        id,
        &opts.source,
        &timestamp,
        &timestamp,
        opts.rev,
        opts.render.as_ref(),
        Vec::new(),
    ))
}

/// Convert one legacy equation from a scanned package.
pub fn convert_legacy_equation(
    eq: &LegacyEquation,
    stored: Option<&StoreRecord>,
    opts: &ConvertOptions,
) -> Result<ConvertedEquation, ConvertError> {
    let wrapped = format!("<formularly-root {}>{}</formularly-root>", OMML_NS_DECLS, eq.xml);
    let (omml_children, display_from_xml) = omml_xml_to_ast_children(&wrapped)?;
    let mut warnings = Vec::new();
    let _ = display_from_xml;
    let display = match opts.kind.as_deref() {
        Some("display") => true,
        Some("inline") => false,
        Some(other) => return Err(ConvertError::new(format!("unknown equation kind {:?}", other))),
        None => eq.kind == "display",
    };
    let mut children = omml_children.clone();
    let mut id = opts.id.clone();
    let timestamp = opts.timestamp.clone().unwrap_or_else(utc_now_iso);
    let mut created = timestamp.clone();
    let mut updated = timestamp.clone();
    let mut rev = opts.rev;
    let mut stored_used = false;
    if let Some(rec) = stored {
        if id.is_none() && !rec.id.is_empty() {
            id = Some(rec.id.clone());
        }
        if let Some(r) = rec.rev {
            rev = r.max(1);
        }
        if opts.prefer_stored_ast {
            if let Some(ast) = &rec.ast {
                if let Some(stored_children) = ast.get("children").and_then(|c| c.as_array()) {
                    if !stored_children.is_empty() {
                        let normalised = normalise_children(stored_children.clone());
                        if canonical_json(&Value::Array(normalised.clone()))
                            != canonical_json(&Value::Array(omml_children.clone()))
                        {
                            warnings.push("stored AST differs from the OMML content; stored AST used".to_string());
                        }
                        children = normalised;
                        stored_used = true;
                    }
                }
            }
        }
    }
    if !stored_used {
        children = normalise_children(children);
    }
    let eq_id = id.or_else(|| eq.eq_id.clone()).unwrap_or_else(|| {
        let ast = math_doc(children.clone(), display);
        let latex = to_latex(&ast);
        derive_id(&format!("{}\n{}", canonical_json(&ast), latex))
    });
    if opts.timestamp.is_none() {
        if let Some(rec) = stored {
            if let Some(c) = rec.created.as_ref() {
                created = c.clone();
            }
            if let Some(u) = rec.updated.as_ref() {
                updated = u.clone();
            }
        }
    }
    let mut converted = finish(
        children,
        display,
        eq_id,
        &opts.source,
        &created,
        &updated,
        rev,
        opts.render.as_ref(),
        warnings,
    );
    converted.part = Some(eq.part.clone());
    converted.index = Some(eq.index);
    converted.sdt_tag = eq.sdt_tag.clone();
    converted.bookmark = eq.bookmark.clone();
    converted.legacy_xml = Some(eq.xml.clone());
    Ok(converted)
}

/// Convert every legacy equation in a `.docx` or `.pptx` package.
pub fn convert_package(bytes: &[u8], opts: &ConvertOptions) -> Result<PackageConvertReport, ConvertError> {
    let report = scan_package(bytes)?;
    let store_lookup: BTreeMap<String, StoreRecord> = report
        .store
        .iter()
        .map(|r| (r.id.clone(), r.clone()))
        .collect();
    let mut out = PackageConvertReport {
        format: report.format.clone(),
        store_records: report.store_records,
        ..Default::default()
    };
    out.warnings.extend(report.warnings.iter().cloned());
    for eq in &report.legacy {
        let stored = eq
            .eq_id
            .as_deref()
            .and_then(|id| store_lookup.get(id))
            .cloned();
        match convert_legacy_equation(eq, stored.as_ref(), opts) {
            Ok(conv) => {
                if conv.chemistry {
                    out.chemistry += 1;
                }
                out.equations.push(conv);
            }
            Err(e) => out.warnings.push(format!("{}[{}]: {}", eq.part, eq.index, e.0)),
        }
    }
    out.converted = out.equations.len();
    Ok(out)
}

/// Validate a payload JSON string and report hash/structure issues.
pub fn validate_payload_json(text: &str) -> Result<Vec<String>, ConvertError> {
    let value: Value = serde_json::from_str(text)
        .map_err(|e| ConvertError::new(format!("payload is not valid JSON: {}", e)))?;
    let Some(obj) = value.as_object() else {
        return Ok(vec!["payload is not an object".to_string()]);
    };
    let mut issues = Vec::new();
    if obj.get("format").and_then(|v| v.as_str()) != Some(PAYLOAD_FORMAT) {
        issues.push(format!("payload.format must be {:?}", PAYLOAD_FORMAT));
    }
    if obj.get("version").and_then(|v| v.as_i64()) != Some(PAYLOAD_VERSION) {
        issues.push(format!("payload.version must be {}", PAYLOAD_VERSION));
    }
    match obj.get("id").and_then(|v| v.as_str()) {
        Some(id) if id.starts_with("eq_") && id.len() == 15 && id[3..].bytes().all(|b| ID_ALPHABET.contains(&b)) => {}
        _ => issues.push("payload.id is not a valid equation id".to_string()),
    }
    if obj.get("ast").map(|v| v.is_object()).unwrap_or(false) == false {
        issues.push("payload.ast must be an object".to_string());
    }
    if obj.get("hashes").is_some() {
        issues.extend(verify_payload_hashes(&value));
    }
    Ok(issues)
}

/// Parse a payload, serialize it canonically, parse again and check equality.
/// Returns the canonical JSON text.
pub fn roundtrip_payload_json(text: &str) -> Result<String, ConvertError> {
    let value: Value = serde_json::from_str(text)
        .map_err(|e| ConvertError::new(format!("payload is not valid JSON: {}", e)))?;
    if !value.is_object() {
        return Err(ConvertError::new("payload is not a JSON object"));
    }
    let canonical = canonical_json(&value);
    let again: Value = serde_json::from_str(&canonical)
        .map_err(|e| ConvertError::new(format!("canonical payload did not parse back: {}", e)))?;
    if canonical_json(&again) != canonical {
        return Err(ConvertError::new("canonical round-trip changed the payload"));
    }
    Ok(canonical)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn utc_formatting_and_ids() {
        assert_eq!(format_utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(format_utc(951_782_400), "2000-02-29T00:00:00Z");
        assert_eq!(format_utc(1_767_225_600), "2026-01-01T00:00:00Z");
        let a = derive_id("same input");
        let b = derive_id("same input");
        let c = derive_id("other input");
        assert_eq!(a, b);
        assert_ne!(a, c);
        assert_eq!(a.len(), 15);
        assert!(a.starts_with("eq_"));
        assert!(a[3..].bytes().all(|x| ID_ALPHABET.contains(&x)));
    }
}
