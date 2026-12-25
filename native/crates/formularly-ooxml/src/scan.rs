//! OOXML package scanner: own OLE equations, legacy OMML, and payload carriers.
//!
//! Works on `.docx` and `.pptx` byte buffers.  For every Formularly own
//! equation (a `w:object` with an `o:OLEObject` in Word or a `p:oleObj` in
//! PowerPoint whose ProgID is `Formularly.Equation`) the scanner resolves the
//! image and embedding relationships, reads the stored payload from the OLE
//! stream, the PNG/SVG metadata or the customXml store, and reports whether
//! its hashes and canonical serialisation agree.  Legacy Word equations
//! (`m:oMathPara` / `m:oMath`) and PowerPoint equations (`a14:m`) are listed
//! with their anchor information and XML so the converter can rewrite them.

use std::collections::BTreeMap;
use std::io::{Cursor, Read};
use std::path::Path;

use roxmltree::{Document, Node};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::canonical::{canonical_json, verify_payload_hashes};
use crate::cfb::{is_cfb, read_cfb};
use crate::error::ConvertError;

pub const PROGID: &str = "Formularly.Equation";
pub const PROGID_ALIASES: &[&str] = &["Formularly.Equation", "Formularly.Equation.1"];
pub const FORMULARLY_CLSID: &str = "{14209B92-0A1B-571E-AF61-84383679BB38}";
pub const OLE_STREAM_NAME: &str = "Formularly Equation";
pub const W_NS: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
pub const M_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/math";
pub const R_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
pub const P_NS: &str = "http://schemas.openxmlformats.org/presentationml/2006/main";
pub const A_NS: &str = "http://schemas.openxmlformats.org/drawingml/2006/main";
pub const MC_NS: &str = "http://schemas.openxmlformats.org/markup-compatibility/2006";
pub const A14_NS: &str = "http://schemas.microsoft.com/office/drawing/2010/main";
pub const V_NS: &str = "urn:schemas-microsoft-com:vml";
pub const O_NS: &str = "urn:schemas-microsoft-com:office:office";
pub const ASVG_NS: &str = "http://schemas.microsoft.com/office/drawing/2016/SVG/main";
pub const MEQ_NS: &str = "urn:openmath:eq:1";
pub const FEQ_NS: &str = "urn:formularly:equation:1";

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct ScanReport {
    pub format: String,
    pub parts_scanned: Vec<String>,
    pub own_count: usize,
    pub legacy_count: usize,
    pub store_records: usize,
    pub own: Vec<OwnEquation>,
    pub legacy: Vec<LegacyEquation>,
    pub store: Vec<StoreRecord>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct OwnEquation {
    pub part: String,
    pub host: String,
    pub prog_id: String,
    pub eq_id: Option<String>,
    pub anchor: String,
    pub shape_id: Option<String>,
    pub object_id: Option<String>,
    pub rel_id: Option<String>,
    pub embedding_part: Option<String>,
    pub image_part: Option<String>,
    pub svg_part: Option<String>,
    pub display: Option<bool>,
    pub numbered: bool,
    pub payload_carrier: Option<String>,
    pub payload: Option<Value>,
    pub payload_format: Option<String>,
    pub payload_valid: bool,
    pub payload_issues: Vec<String>,
    pub canonical_payload: Option<String>,
    pub canonical_roundtrip: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct LegacyEquation {
    pub part: String,
    pub index: usize,
    pub kind: String,
    pub xml: String,
    pub eq_id: Option<String>,
    pub sdt_tag: Option<String>,
    pub sdt_id: Option<String>,
    pub bookmark: Option<String>,
    pub numbering_bookmark: Option<String>,
    pub numbered: bool,
    pub paragraph_index: Option<usize>,
    pub shape_name: Option<String>,
    pub shape_id: Option<String>,
    pub offset_emu: Option<[i64; 2]>,
    pub extent_emu: Option<[i64; 2]>,
    pub stored_latex: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct StoreRecord {
    pub part: String,
    pub namespace: String,
    pub id: String,
    pub kind: Option<String>,
    pub rev: Option<i64>,
    pub source: Option<String>,
    pub created: Option<String>,
    pub updated: Option<String>,
    pub latex: Option<String>,
    pub ast: Option<Value>,
    pub payload: Option<Value>,
    pub anchor_tag: Option<String>,
}

fn local<'a, 'i>(node: Node<'a, 'i>) -> &'a str {
    node.tag_name().name()
}

fn ns<'a, 'i>(node: Node<'a, 'i>) -> &'a str {
    node.tag_name().namespace().unwrap_or("")
}

fn attr_local<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
    node.attributes().find(|a| a.name() == name).map(|a| a.value())
}

fn attr_r_id<'a>(node: Node<'a, '_>) -> Option<&'a str> {
    node.attributes()
        .find(|a| a.name() == "id" && a.namespace() == Some(R_NS))
        .map(|a| a.value())
        .or_else(|| attr_local(node, "r:id"))
}

fn attr_by_any<'a>(node: Node<'a, '_>, names: &[&str]) -> Option<&'a str> {
    node.attributes()
        .find(|a| names.contains(&a.name()))
        .map(|a| a.value())
}

/// Read every part of a zip package into memory.
pub fn read_package(bytes: &[u8]) -> Result<BTreeMap<String, Vec<u8>>, ConvertError> {
    let cursor = Cursor::new(bytes);
    let mut archive = zip::ZipArchive::new(cursor)
        .map_err(|e| ConvertError::new(format!("cannot open zip package: {}", e)))?;
    let mut parts = BTreeMap::new();
    for i in 0..archive.len() {
        let mut file = archive
            .by_index(i)
            .map_err(|e| ConvertError::new(format!("cannot read zip entry {}: {}", i, e)))?;
        if file.is_dir() {
            continue;
        }
        if file.size() > 256 * 1024 * 1024 {
            return Err(ConvertError::new(format!(
                "zip entry {} is too large ({} bytes)",
                file.name(),
                file.size()
            )));
        }
        let name = file.name().to_string();
        let mut buf = Vec::with_capacity(file.size() as usize);
        file.read_to_end(&mut buf)
            .map_err(|e| ConvertError::new(format!("cannot read {}: {}", name, e)))?;
        parts.insert(name, buf);
    }
    Ok(parts)
}

pub fn package_format(parts: &BTreeMap<String, Vec<u8>>) -> Option<&'static str> {
    if parts.contains_key("word/document.xml") {
        Some("docx")
    } else if parts.contains_key("ppt/presentation.xml") {
        Some("pptx")
    } else {
        None
    }
}

fn xml_text(parts: &BTreeMap<String, Vec<u8>>, name: &str) -> Option<String> {
    parts.get(name).and_then(|b| String::from_utf8(b.clone()).ok())
}

// ---------------------------------------------------------------------------
// Relationships
// ---------------------------------------------------------------------------
#[derive(Debug, Clone, Default)]
struct RelInfo {
    target: String,
    external: bool,
}

fn rels_part_for(part: &str) -> String {
    match part.rsplit_once('/') {
        Some((dir, base)) => format!("{}/_rels/{}.rels", dir, base),
        None => format!("_rels/{}.rels", part),
    }
}

fn resolve_target(source_part: &str, target: &str) -> String {
    let target = target.replace('\\', "/");
    if let Some(rest) = target.strip_prefix('/') {
        return rest.to_string();
    }
    let mut segments: Vec<String> = Vec::new();
    if let Some((dir, _)) = source_part.rsplit_once('/') {
        for seg in dir.split('/') {
            if !seg.is_empty() {
                segments.push(seg.to_string());
            }
        }
    }
    for seg in target.split('/') {
        match seg {
            "" | "." => {}
            ".." => {
                segments.pop();
            }
            other => segments.push(other.to_string()),
        }
    }
    segments.join("/")
}

fn load_rels(parts: &BTreeMap<String, Vec<u8>>, part: &str) -> BTreeMap<String, RelInfo> {
    let rels_name = rels_part_for(part);
    let Some(text) = xml_text(parts, &rels_name) else {
        return BTreeMap::new();
    };
    let Ok(doc) = Document::parse(&text) else {
        return BTreeMap::new();
    };
    let mut out = BTreeMap::new();
    for node in doc.descendants() {
        if !node.is_element() || local(node) != "Relationship" {
            continue;
        }
        let Some(id) = attr_local(node, "Id") else { continue };
        let target = attr_local(node, "Target").unwrap_or("").to_string();
        let external = attr_local(node, "TargetMode").map(|m| m.eq_ignore_ascii_case("External")).unwrap_or(false);
        out.insert(
            id.to_string(),
            RelInfo {
                target: if external { target } else { resolve_target(part, &target) },
                external,
            },
        );
    }
    out
}

// ---------------------------------------------------------------------------
// PNG / SVG payload carriers
// ---------------------------------------------------------------------------
fn png_text_chunks(data: &[u8]) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    if data.len() < 8 || &data[..8] != b"\x89PNG\r\n\x1a\n" {
        return out;
    }
    let mut pos = 8usize;
    while pos + 12 <= data.len() {
        let len = u32::from_be_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]]) as usize;
        let ctype = &data[pos + 4..pos + 8];
        let start = pos + 8;
        let end = start.saturating_add(len);
        if end + 4 > data.len() {
            break;
        }
        let payload = &data[start..end];
        let chunk_type = String::from_utf8_lossy(ctype).to_string();
        if matches!(chunk_type.as_str(), "tEXt" | "iTXt" | "zTXt") {
            if let Some(nul) = payload.iter().position(|b| *b == 0) {
                let keyword = String::from_utf8_lossy(&payload[..nul]).to_string();
                let rest = &payload[nul + 1..];
                let text = match chunk_type.as_str() {
                    "tEXt" => Some(rest.iter().map(|b| *b as char).collect::<String>()),
                    "zTXt" => {
                        if rest.is_empty() {
                            None
                        } else {
                            let mut decoder = flate2::read::ZlibDecoder::new(&rest[1..]);
                            let mut buf = Vec::new();
                            decoder.read_to_end(&mut buf).ok().map(|_| String::from_utf8_lossy(&buf).to_string())
                        }
                    }
                    "iTXt" => {
                        if rest.len() < 2 {
                            None
                        } else {
                            let flag = rest[0];
                            let mut idx = 2usize;
                            let mut parts: Vec<&[u8]> = Vec::new();
                            let mut start_part = idx;
                            while idx < rest.len() && parts.len() < 2 {
                                if rest[idx] == 0 {
                                    parts.push(&rest[start_part..idx]);
                                    start_part = idx + 1;
                                }
                                idx += 1;
                            }
                            if parts.len() < 2 {
                                None
                            } else {
                                let text_bytes = &rest[start_part..];
                                if flag == 1 {
                                    let mut decoder = flate2::read::ZlibDecoder::new(text_bytes);
                                    let mut buf = Vec::new();
                                    decoder
                                        .read_to_end(&mut buf)
                                        .ok()
                                        .map(|_| String::from_utf8_lossy(&buf).to_string())
                                } else {
                                    Some(String::from_utf8_lossy(text_bytes).to_string())
                                }
                            }
                        }
                    }
                    _ => None,
                };
                if let Some(t) = text {
                    out.insert(keyword, t);
                }
            }
        }
        pos = end + 4;
    }
    out
}

pub fn extract_png_payload(data: &[u8]) -> Option<Value> {
    let chunks = png_text_chunks(data);
    for keyword in ["Formularly", "formularly.equation", "FormularlyEquation"] {
        if let Some(text) = chunks.get(keyword) {
            if let Ok(v) = serde_json::from_str::<Value>(text) {
                return Some(v);
            }
        }
    }
    None
}

pub fn extract_svg_payload(data: &[u8]) -> Option<Value> {
    let text = String::from_utf8_lossy(data);
    let doc = Document::parse(&text).ok()?;
    for node in doc.descendants() {
        if node.is_element() && local(node) == "metadata" && attr_local(node, "id") == Some("formularly-equation") {
            let body: String = node
                .descendants()
                .filter(|n| n.is_text())
                .filter_map(|n| n.text())
                .collect();
            let body = body.trim();
            if body.starts_with('{') {
                return serde_json::from_str::<Value>(body).ok();
            }
        }
    }
    None
}

// ---------------------------------------------------------------------------
// customXml store
// ---------------------------------------------------------------------------
fn json_or_none(text: &str) -> Option<Value> {
    serde_json::from_str::<Value>(text.trim()).ok()
}

fn text_of_child(node: Node<'_, '_>, name: &str) -> Option<String> {
    node.children()
        .find(|c| c.is_element() && local(*c) == name)
        .map(|c| {
            c.descendants()
                .filter(|n| n.is_text())
                .filter_map(|n| n.text())
                .collect::<String>()
        })
}

fn parse_store(parts: &BTreeMap<String, Vec<u8>>) -> Vec<StoreRecord> {
    let mut records = Vec::new();
    for (name, bytes) in parts {
        if !name.starts_with("customXml/") || !name.ends_with(".xml") || name.contains("/_rels/") || name.ends_with("itemProps.xml") {
            continue;
        }
        if !name.rsplit('/').next().map(|f| f.starts_with("item") && f.ends_with(".xml")).unwrap_or(false) {
            continue;
        }
        let Ok(text) = String::from_utf8(bytes.clone()) else { continue };
        let Ok(doc) = Document::parse(&text) else { continue };
        let root = doc.root_element();
        let root_ns = ns(root);
        let root_local = local(root);
        let is_store = root_local == "equations" && (root_ns == MEQ_NS || root_ns == FEQ_NS);
        if !is_store {
            // Accept an eqe:equation style item too.
            for node in doc.descendants() {
                if node.is_element() && local(node) == "equation" {
                    if let Some(id) = attr_local(node, "id") {
                        let payload = text_of_child(node, "payload").and_then(|t| json_or_none(&t));
                        let ast = text_of_child(node, "ast").and_then(|t| json_or_none(&t));
                        let latex = text_of_child(node, "latex");
                        records.push(StoreRecord {
                            part: name.clone(),
                            namespace: if root_ns == FEQ_NS { "feq".to_string() } else if root_ns == MEQ_NS { "meq".to_string() } else { "other".to_string() },
                            id: id.to_string(),
                            kind: attr_local(node, "kind").map(|s| s.to_string()),
                            rev: attr_local(node, "rev").and_then(|s| s.parse().ok()),
                            source: attr_local(node, "source").map(|s| s.to_string()),
                            created: attr_local(node, "created").map(|s| s.to_string()),
                            updated: attr_local(node, "updated").map(|s| s.to_string()),
                            latex,
                            ast,
                            payload,
                            anchor_tag: None,
                        });
                    }
                }
            }
            continue;
        }
        for node in root.children().filter(|c| c.is_element()) {
            if local(node) != "equation" {
                continue;
            }
            if root_ns == FEQ_NS {
                let Some(payload) = text_of_child(node, "payload").and_then(|t| json_or_none(&t)) else {
                    continue;
                };
                let id = attr_local(node, "id")
                    .map(|s| s.to_string())
                    .or_else(|| payload.get("id").and_then(|v| v.as_str()).map(|s| s.to_string()))
                    .unwrap_or_default();
                if id.is_empty() {
                    continue;
                }
                records.push(StoreRecord {
                    part: name.clone(),
                    namespace: "feq".to_string(),
                    id,
                    kind: payload.get("kind").and_then(|v| v.as_str()).map(|s| s.to_string()),
                    rev: payload.get("rev").and_then(|v| v.as_i64()),
                    source: payload.get("source").and_then(|v| v.as_str()).map(|s| s.to_string()),
                    created: payload.get("created").and_then(|v| v.as_str()).map(|s| s.to_string()),
                    updated: payload.get("updated").and_then(|v| v.as_str()).map(|s| s.to_string()),
                    latex: payload.get("latex").and_then(|v| v.as_str()).map(|s| s.to_string()),
                    ast: payload.get("ast").cloned(),
                    payload: Some(payload),
                    anchor_tag: None,
                });
            } else {
                let id = attr_local(node, "id").unwrap_or("").to_string();
                if id.is_empty() {
                    continue;
                }
                let ast = text_of_child(node, "ast").and_then(|t| json_or_none(&t));
                let latex = text_of_child(node, "latex").map(|s| s.trim().to_string());
                let payload = text_of_child(node, "payload").and_then(|t| json_or_none(&t));
                records.push(StoreRecord {
                    part: name.clone(),
                    namespace: "meq".to_string(),
                    id,
                    kind: attr_local(node, "kind").map(|s| s.to_string()),
                    rev: attr_local(node, "rev").and_then(|s| s.parse().ok()),
                    source: attr_local(node, "source").map(|s| s.to_string()),
                    created: attr_local(node, "created").map(|s| s.to_string()),
                    updated: attr_local(node, "updated").map(|s| s.to_string()),
                    latex,
                    ast,
                    payload,
                    anchor_tag: None,
                });
            }
        }
    }
    records
}

// ---------------------------------------------------------------------------
// Identifier helpers
// ---------------------------------------------------------------------------
const ID_ALPHABET: &str = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

/// Find an `eq_` id inside arbitrary text (tag, shape name, bookmark, file name).
pub fn find_eq_id(text: &str) -> Option<String> {
    let bytes = text.as_bytes();
    let mut i = 0usize;
    while i + 3 <= bytes.len() {
        if &bytes[i..i + 3] == b"eq_" {
            let mut id = String::from("eq_");
            let mut j = i + 3;
            while j < bytes.len() && id.len() < 3 + 12 {
                let c = bytes[j] as char;
                if ID_ALPHABET.contains(c) {
                    id.push(c);
                    j += 1;
                } else {
                    break;
                }
            }
            if id.len() == 3 + 12 {
                return Some(id);
            }
        }
        i += 1;
    }
    None
}

fn parse_legacy_tag(tag: &str) -> Option<String> {
    let value = tag.trim();
    let stripped = value
        .strip_prefix("meq:")
        .or_else(|| value.strip_prefix("eqe:v1:"))
        .or_else(|| value.strip_prefix("eqe:v2:"))
        .or_else(|| value.strip_prefix("formularly:"))
        .or_else(|| value.strip_prefix("formularly-eq:"))
        .unwrap_or(value);
    if let Some(id) = find_eq_id(stripped) {
        return Some(id);
    }
    let v = stripped.trim();
    if v.len() == 12 && v.bytes().all(|b| ID_ALPHABET.contains(b as char)) {
        return Some(format!("eq_{}", v));
    }
    None
}

fn cfb_is_formularly(bytes: &[u8]) -> Option<(bool, Option<Value>)> {
    if !is_cfb(bytes) {
        return None;
    }
    let cfb = read_cfb(bytes).ok()?;
    let clsid_match = cfb.clsid_string() == FORMULARLY_CLSID;
    let stream = cfb.stream(OLE_STREAM_NAME);
    let payload = stream.and_then(|s| {
        let text = String::from_utf8_lossy(s);
        serde_json::from_str::<Value>(text.trim()).ok()
    });
    let is_formularly = clsid_match || payload.is_some() || cfb.has_stream(OLE_STREAM_NAME);
    Some((is_formularly, payload))
}

// ---------------------------------------------------------------------------
// Word / PowerPoint walking
// ---------------------------------------------------------------------------
struct PartContext<'a> {
    part: String,
    rels: BTreeMap<String, RelInfo>,
    parts: &'a BTreeMap<String, Vec<u8>>,
}

fn sdt_info(node: Node<'_, '_>) -> (Option<String>, Option<String>) {
    // (tag, id) of the nearest ancestor w:sdt.
    for anc in node.ancestors() {
        if anc.is_element() && local(anc) == "sdt" && ns(anc) == W_NS {
            let mut tag = None;
            let mut id = None;
            for child in anc.descendants() {
                if !child.is_element() {
                    continue;
                }
                if local(child) == "tag" && ns(child) == W_NS {
                    tag = attr_local(child, "val").map(|s| s.to_string());
                } else if local(child) == "id" && ns(child) == W_NS && id.is_none() {
                    id = attr_local(child, "val").map(|s| s.to_string());
                }
                if tag.is_some() && id.is_some() {
                    break;
                }
            }
            return (tag, id);
        }
    }
    (None, None)
}

fn paragraph_facts(doc: &Document<'_>) -> Vec<(usize, usize, bool, bool)> {
    // (start, end, numbered, centered)
    let mut out = Vec::new();
    for node in doc.descendants() {
        if !node.is_element() || local(node) != "p" || ns(node) != W_NS {
            continue;
        }
        let range = node.range();
        let mut numbered = false;
        let mut centered = false;
        let mut has_tabs = false;
        let mut has_tab_run = false;
        for d in node.descendants() {
            if !d.is_element() {
                continue;
            }
            match local(d) {
                "instrText" => {
                    let text: String = d.descendants().filter_map(|n| n.text()).collect();
                    if text.contains("SEQ") {
                        numbered = true;
                    }
                }
                "jc" => {
                    if attr_local(d, "val") == Some("center") {
                        centered = true;
                    }
                }
                "tabs" => has_tabs = true,
                "tab" => has_tab_run = true,
                _ => {}
            }
        }
        if (has_tabs || has_tab_run) && node.descendants().any(|d| local(d) == "instrText") {
            centered = true;
        }
        out.push((range.start, range.end, numbered, centered));
    }
    out
}

fn containing_paragraph(paras: &[(usize, usize, bool, bool)], pos: usize) -> Option<(usize, bool, bool)> {
    let mut best_idx: Option<usize> = None;
    let mut best_len = usize::MAX;
    for (idx, p) in paras.iter().enumerate() {
        if p.0 <= pos && pos < p.1 {
            let len = p.1 - p.0;
            if len < best_len {
                best_idx = Some(idx);
                best_len = len;
            }
        }
    }
    best_idx.map(|idx| (idx + 1, paras[idx].2, paras[idx].3))
}

fn word_paragraph_bookmarks(doc: &Document<'_>, para_start: usize) -> (Option<String>, Option<String>, bool) {
    let mut bookmark = None;
    let mut numbering = None;
    let mut numbered = false;
    for node in doc.descendants() {
        if !node.is_element() {
            continue;
        }
        let pos = node.range().start;
        if local(node) == "bookmarkStart" && node.range().start >= para_start {
            if let Some(name) = attr_local(node, "name") {
                if name.starts_with("meqnum_") && numbering.is_none() {
                    numbering = Some(name.to_string());
                } else if (name.starts_with("meq_eq_") || name.starts_with("feq_eq_")) && bookmark.is_none() {
                    bookmark = Some(name.to_string());
                }
            }
        }
        if local(node) == "instrText" {
            let text: String = node.descendants().filter_map(|n| n.text()).collect();
            if text.contains("SEQ") && pos >= para_start {
                numbered = true;
            }
        }
    }
    (bookmark, numbering, numbered)
}

fn extract_own_payload(
    ctx: &PartContext<'_>,
    embedding_part: Option<&str>,
    image_part: Option<&str>,
    svg_part: Option<&str>,
    store_lookup: &BTreeMap<String, StoreRecord>,
    eq_id: Option<&str>,
) -> (Option<String>, Option<Value>, Option<String>, bool, Vec<String>, Option<String>, bool) {
    let mut issues: Vec<String> = Vec::new();
    let mut payload: Option<Value> = None;
    let mut carrier: Option<String> = None;
    if let Some(part) = embedding_part {
        if let Some(bytes) = ctx.parts.get(part) {
            if is_cfb(bytes) {
                match read_cfb(bytes) {
                    Ok(cfb) => {
                        if let Some(stream) = cfb.stream(OLE_STREAM_NAME) {
                            let text = String::from_utf8_lossy(stream);
                            match serde_json::from_str::<Value>(text.trim()) {
                                Ok(v) => {
                                    payload = Some(v);
                                    carrier = Some("ole".to_string());
                                }
                                Err(e) => issues.push(format!("ole payload is not JSON: {}", e)),
                            }
                        }
                    }
                    Err(e) => issues.push(format!("cannot read compound file: {}", e)),
                }
            } else if !bytes.is_empty() {
                issues.push("embedding is not a compound file".to_string());
            }
        } else {
            issues.push(format!("embedding part {} is missing", part));
        }
    }
    if payload.is_none() {
        if let Some(part) = image_part {
            if let Some(bytes) = ctx.parts.get(part) {
                if part.ends_with(".png") {
                    if let Some(v) = extract_png_payload(bytes) {
                        payload = Some(v);
                        carrier = Some("png".to_string());
                    }
                } else if part.ends_with(".svg") {
                    if let Some(v) = extract_svg_payload(bytes) {
                        payload = Some(v);
                        carrier = Some("svg".to_string());
                    }
                }
            }
        }
    }
    if payload.is_none() {
        if let Some(part) = svg_part {
            if let Some(bytes) = ctx.parts.get(part) {
                if let Some(v) = extract_svg_payload(bytes) {
                    payload = Some(v);
                    carrier = Some("svg".to_string());
                }
            }
        }
    }
    if payload.is_none() {
        if let Some(id) = eq_id {
            if let Some(rec) = store_lookup.get(id) {
                if let Some(p) = &rec.payload {
                    payload = Some(p.clone());
                    carrier = Some("store".to_string());
                }
            }
        }
    }
    let mut format = None;
    let mut valid = false;
    let mut canonical = None;
    let mut roundtrip = false;
    if let Some(p) = &payload {
        format = p.get("format").and_then(|v| v.as_str()).map(|s| s.to_string());
        let has_ast = p.get("ast").map(|v| v.is_object()).unwrap_or(false);
        let has_id = p.get("id").and_then(|v| v.as_str()).map(|s| !s.is_empty()).unwrap_or(false);
        valid = has_ast && has_id;
        if p.get("hashes").is_some() {
            let hash_issues = verify_payload_hashes(p);
            if !hash_issues.is_empty() {
                valid = false;
                issues.extend(hash_issues);
            }
        }
        let canon = canonical_json(p);
        canonical = Some(canon.clone());
        roundtrip = serde_json::from_str::<Value>(&canon)
            .map(|v| canonical_json(&v) == canon)
            .unwrap_or(false);
        if !roundtrip {
            issues.push("canonical round-trip changed the payload".to_string());
        }
    }
    (carrier, payload, format, valid, issues, canonical, roundtrip)
}

fn scan_word_part(
    ctx: &PartContext<'_>,
    text: &str,
    report: &mut ScanReport,
    store_lookup: &BTreeMap<String, StoreRecord>,
) -> Result<(), ConvertError> {
    let doc = Document::parse(text).map_err(|e| ConvertError::new(format!("invalid XML in {}: {}", ctx.part, e)))?;
    let paras = paragraph_facts(&doc);
    let mut legacy_index = 0usize;

    // Legacy OMML equations.
    for node in doc.descendants() {
        if !node.is_element() || ns(node) != M_NS {
            continue;
        }
        let name = local(node);
        if name != "oMathPara" && name != "oMath" {
            continue;
        }
        if name == "oMath" {
            let in_para = node
                .ancestors()
                .any(|a| a.is_element() && local(a) == "oMathPara" && ns(a) == M_NS);
            if in_para {
                continue;
            }
        }
        legacy_index += 1;
        let range = node.range();
        let xml = text[range.clone()].to_string();
        let (sdt_tag, sdt_id) = sdt_info(node);
        let eq_id = sdt_tag.as_deref().and_then(parse_legacy_tag);
        let (para_idx, numbered_para, centered) = containing_paragraph(&paras, range.start)
            .map(|(i, n, c)| (Some(i), n, c))
            .unwrap_or((None, false, false));
        let (bookmark, numbering_bookmark, numbered_fields) = match para_idx {
            Some(i) => {
                let start = paras.get(i - 1).map(|p| p.0).unwrap_or(0);
                word_paragraph_bookmarks(&doc, start)
            }
            None => (None, None, false),
        };
        let numbered = numbered_para || numbered_fields;
        let kind = if name == "oMathPara" { "display" } else { "inline" }.to_string();
        let _ = centered;
        let stored = eq_id.as_deref().and_then(|id| store_lookup.get(id));
        report.legacy.push(LegacyEquation {
            part: ctx.part.clone(),
            index: legacy_index,
            kind,
            xml,
            eq_id,
            sdt_tag,
            sdt_id,
            bookmark,
            numbering_bookmark,
            numbered,
            paragraph_index: para_idx,
            shape_name: None,
            shape_id: None,
            offset_emu: None,
            extent_emu: None,
            stored_latex: stored.and_then(|s| s.latex.clone()),
        });
    }

    // Own OLE objects: w:object with o:OLEObject.
    for node in doc.descendants() {
        if !node.is_element() || local(node) != "object" || ns(node) != W_NS {
            continue;
        }
        let ole = node.descendants().find(|d| d.is_element() && local(*d) == "OLEObject");
        let shape = node.descendants().find(|d| d.is_element() && local(*d) == "shape");
        let imagedata = node.descendants().find(|d| d.is_element() && local(*d) == "imagedata");
        let prog_id = ole
            .and_then(|o| attr_by_any(o, &["ProgID", "progId", "progid"]))
            .unwrap_or("")
            .to_string();
        let shape_id = ole
            .and_then(|o| attr_by_any(o, &["ShapeID", "shapeId"]))
            .map(|s| s.to_string())
            .or_else(|| shape.and_then(|s| attr_local(s, "id")).map(|s| s.to_string()));
        let object_id = ole.and_then(|o| attr_local(o, "ObjectID")).map(|s| s.to_string());
        let ole_rid = ole.and_then(attr_r_id).map(|s| s.to_string());
        let img_rid = imagedata.and_then(attr_r_id).map(|s| s.to_string());
        let rel_id = ole_rid.clone();
        let embedding_part = ole_rid
            .as_deref()
            .and_then(|rid| ctx.rels.get(rid))
            .filter(|r| !r.external)
            .map(|r| r.target.clone());
        let image_part = img_rid
            .as_deref()
            .and_then(|rid| ctx.rels.get(rid))
            .filter(|r| !r.external)
            .map(|r| r.target.clone());
        let mut is_own = PROGID_ALIASES.contains(&prog_id.as_str());
        let mut cfb_payload: Option<Value> = None;
        if let Some(part) = &embedding_part {
            if let Some(bytes) = ctx.parts.get(part) {
                if let Some((own, payload)) = cfb_is_formularly(bytes) {
                    if own {
                        is_own = true;
                    }
                    cfb_payload = payload;
                }
            }
        }
        if !is_own {
            continue;
        }
        let (sdt_tag, sdt_id) = sdt_info(node);
        let mut eq_id = shape_id.as_deref().and_then(find_eq_id);
        if eq_id.is_none() {
            eq_id = embedding_part.as_deref().and_then(find_eq_id);
        }
        if eq_id.is_none() {
            eq_id = sdt_tag.as_deref().and_then(parse_legacy_tag);
        }
        if eq_id.is_none() {
            eq_id = object_id.as_deref().and_then(find_eq_id);
        }
        let range = node.range();
        let para = containing_paragraph(&paras, range.start);
        let numbered = para.map(|p| p.1).unwrap_or(false);
        let display = if numbered { Some(true) } else { para.map(|p| p.2) };
        let (carrier, mut payload, format, mut valid, mut issues, canonical, roundtrip) = extract_own_payload(
            ctx,
            embedding_part.as_deref(),
            image_part.as_deref(),
            None,
            store_lookup,
            eq_id.as_deref(),
        );
        if payload.is_none() {
            if let Some(p) = cfb_payload {
                payload = Some(p);
            }
        }
        if payload.is_none() {
            issues.push("no payload found in OLE stream, picture metadata or store".to_string());
        }
        valid = valid && payload.is_some();
        let _ = sdt_id;
        report.own.push(OwnEquation {
            part: ctx.part.clone(),
            host: "word".to_string(),
            prog_id,
            eq_id,
            anchor: "object".to_string(),
            shape_id,
            object_id,
            rel_id,
            embedding_part,
            image_part,
            svg_part: None,
            display,
            numbered,
            payload_carrier: carrier,
            payload,
            payload_format: format,
            payload_valid: valid,
            payload_issues: issues,
            canonical_payload: canonical,
            canonical_roundtrip: roundtrip,
        });
    }
    Ok(())
}

fn ppt_shape_info(node: Node<'_, '_>) -> (Option<String>, Option<String>, Option<[i64; 2]>, Option<[i64; 2]>) {
    // Find the enclosing shape/graphicFrame and read cNvPr name/id and xfrm.
    let mut name = None;
    let mut id = None;
    let mut offset = None;
    let mut extent = None;
    for anc in node.ancestors() {
        if !anc.is_element() {
            continue;
        }
        let l = local(anc);
        if matches!(l, "sp" | "pic" | "graphicFrame" | "grpSp") && ns(anc) == P_NS {
            for d in anc.descendants() {
                if !d.is_element() {
                    continue;
                }
                if local(d) == "cNvPr" && name.is_none() {
                    name = attr_local(d, "name").map(|s| s.to_string());
                    id = attr_local(d, "id").map(|s| s.to_string());
                } else if local(d) == "off" && offset.is_none() && ns(d) == A_NS {
                    let x = attr_local(d, "x").and_then(|v| v.parse().ok()).unwrap_or(0);
                    let y = attr_local(d, "y").and_then(|v| v.parse().ok()).unwrap_or(0);
                    offset = Some([x, y]);
                } else if local(d) == "ext" && extent.is_none() && ns(d) == A_NS {
                    let cx = attr_local(d, "cx").and_then(|v| v.parse().ok()).unwrap_or(0);
                    let cy = attr_local(d, "cy").and_then(|v| v.parse().ok()).unwrap_or(0);
                    extent = Some([cx, cy]);
                }
            }
            break;
        }
    }
    (name, id, offset, extent)
}

fn walk_ppt_effective<'a, 'i>(
    node: Node<'a, 'i>,
    out: &mut Vec<Node<'a, 'i>>,
) {
    if !node.is_element() {
        return;
    }
    if local(node) == "AlternateContent" && ns(node) == MC_NS {
        let choice = node
            .children()
            .find(|c| c.is_element() && local(*c) == "Choice" && ns(*c) == MC_NS);
        if let Some(choice) = choice {
            for c in choice.children().filter(|c| c.is_element()) {
                walk_ppt_effective(c, out);
            }
            return;
        }
        let fallback = node
            .children()
            .find(|c| c.is_element() && local(*c) == "Fallback" && ns(*c) == MC_NS);
        if let Some(fallback) = fallback {
            for c in fallback.children().filter(|c| c.is_element()) {
                walk_ppt_effective(c, out);
            }
        }
        return;
    }
    out.push(node);
    for c in node.children().filter(|c| c.is_element()) {
        walk_ppt_effective(c, out);
    }
}

fn scan_ppt_part(
    ctx: &PartContext<'_>,
    text: &str,
    report: &mut ScanReport,
    store_lookup: &BTreeMap<String, StoreRecord>,
) -> Result<(), ConvertError> {
    let doc = Document::parse(text).map_err(|e| ConvertError::new(format!("invalid XML in {}: {}", ctx.part, e)))?;
    let root = doc.root_element();
    let mut nodes = Vec::new();
    walk_ppt_effective(root, &mut nodes);

    // Legacy equations inside a14:m or m:oMathPara / m:oMath.
    let mut legacy_index = 0usize;
    for node in &nodes {
        let name = local(*node);
        if ns(*node) != M_NS || (name != "oMathPara" && name != "oMath") {
            continue;
        }
        if name == "oMath" {
            let in_para = node
                .ancestors()
                .any(|a| a.is_element() && local(a) == "oMathPara" && ns(a) == M_NS);
            if in_para {
                continue;
            }
        }
        // Only count math that sits in a presentation text body or a14:m wrapper.
        let in_a14 = node
            .ancestors()
            .any(|a| a.is_element() && ns(a) == A14_NS);
        let in_p = node.ancestors().any(|a| a.is_element() && matches!(local(a), "sp" | "graphicFrame") && ns(a) == P_NS);
        if !in_a14 && !in_p {
            continue;
        }
        legacy_index += 1;
        let range = node.range();
        let xml = text[range.clone()].to_string();
        let (shape_name, shape_id, offset, extent) = ppt_shape_info(*node);
        let kind = if name == "oMathPara" { "display" } else { "inline" }.to_string();
        report.legacy.push(LegacyEquation {
            part: ctx.part.clone(),
            index: legacy_index,
            kind,
            xml,
            eq_id: shape_name.as_deref().and_then(find_eq_id),
            sdt_tag: None,
            sdt_id: None,
            bookmark: None,
            numbering_bookmark: None,
            numbered: false,
            paragraph_index: None,
            shape_name,
            shape_id,
            offset_emu: offset,
            extent_emu: extent,
            stored_latex: None,
        });
    }

    // Own OLE objects: p:oleObj with ProgID Formularly.Equation.
    for node in &nodes {
        if local(*node) != "oleObj" || ns(*node) != P_NS {
            continue;
        }
        let prog_id = attr_by_any(*node, &["progId", "ProgID", "progid"])
            .unwrap_or("")
            .to_string();
        let rid = attr_r_id(*node).map(|s| s.to_string());
        let embedding_part = rid
            .as_deref()
            .and_then(|r| ctx.rels.get(r))
            .filter(|r| !r.external)
            .map(|r| r.target.clone());
        let mut is_own = PROGID_ALIASES.contains(&prog_id.as_str());
        if let Some(part) = &embedding_part {
            if let Some(bytes) = ctx.parts.get(part) {
                if let Some((own, _)) = cfb_is_formularly(bytes) {
                    if own {
                        is_own = true;
                    }
                }
            }
        }
        if !is_own {
            continue;
        }
        let mut image_rid = None;
        let mut svg_rid = None;
        let mut picture_nodes: Vec<Node<'_, '_>> = node.descendants().collect();
        if let Some(ac) = node
            .ancestors()
            .find(|a| a.is_element() && local(*a) == "AlternateContent" && ns(*a) == MC_NS)
        {
            for fb in ac
                .children()
                .filter(|c| c.is_element() && local(*c) == "Fallback" && ns(*c) == MC_NS)
            {
                picture_nodes.extend(fb.descendants());
            }
        }
        for d in picture_nodes {
            if !d.is_element() {
                continue;
            }
            if local(d) == "blip" {
                if let Some(b) = attr_by_any(d, &["embed", "r:embed"]) {
                    if image_rid.is_none() {
                        image_rid = Some(b.to_string());
                    }
                }
            } else if local(d) == "svgBlip" {
                if let Some(b) = attr_by_any(d, &["embed", "r:embed"]) {
                    svg_rid = Some(b.to_string());
                }
            }
        }
        let image_part = image_rid
            .as_deref()
            .and_then(|r| ctx.rels.get(r))
            .filter(|r| !r.external)
            .map(|r| r.target.clone());
        let svg_part = svg_rid
            .as_deref()
            .and_then(|r| ctx.rels.get(r))
            .filter(|r| !r.external)
            .map(|r| r.target.clone());
        let (shape_name, shape_id, offset, extent) = ppt_shape_info(*node);
        let eq_id = shape_name.as_deref().and_then(find_eq_id)
            .or_else(|| embedding_part.as_deref().and_then(find_eq_id))
            .or_else(|| image_part.as_deref().and_then(find_eq_id))
            .or_else(|| svg_part.as_deref().and_then(find_eq_id));
        let display = Some(nodes_for_ppt_display(*node));
        let numbered = shape_name.as_deref().map(|n| n.starts_with("feqnum_") || n.starts_with("eqnum_")).unwrap_or(false)
            || nodes.iter().any(|n| {
                n.is_element()
                    && local(*n) == "cNvPr"
                    && attr_local(*n, "name").map(|v| v.starts_with("feqnum_")).unwrap_or(false)
            });
        let (carrier, payload, format, valid, issues, canonical, roundtrip) = extract_own_payload(
            ctx,
            embedding_part.as_deref(),
            image_part.as_deref(),
            svg_part.as_deref(),
            store_lookup,
            eq_id.as_deref(),
        );
        let payload_valid = valid && payload.is_some();
        report.own.push(OwnEquation {
            part: ctx.part.clone(),
            host: "powerpoint".to_string(),
            prog_id,
            eq_id,
            anchor: "oleObj".to_string(),
            shape_id,
            object_id: None,
            rel_id: rid,
            embedding_part,
            image_part,
            svg_part,
            display,
            numbered,
            payload_carrier: carrier,
            payload,
            payload_format: format,
            payload_valid,
            payload_issues: issues,
            canonical_payload: canonical,
            canonical_roundtrip: roundtrip,
        });
        let _ = (offset, extent);
    }
    Ok(())
}

fn nodes_for_ppt_display(node: Node<'_, '_>) -> bool {
    // A floating OLE frame is a display object; inline maths lives in a14:m
    // inside a text run.
    for anc in node.ancestors() {
        if anc.is_element() && local(anc) == "graphicFrame" && ns(anc) == P_NS {
            return true;
        }
    }
    false
}

fn is_word_part(name: &str) -> bool {
    if name == "word/document.xml"
        || name == "word/footnotes.xml"
        || name == "word/endnotes.xml"
        || name == "word/comments.xml"
        || name == "word/glossary/document.xml"
    {
        return true;
    }
    let base = name.rsplit('/').next().unwrap_or(name);
    let dir = name.rsplit_once('/').map(|(d, _)| d).unwrap_or("");
    if dir == "word" || dir == "word/glossary" {
        return (base.starts_with("header") || base.starts_with("footer")) && base.ends_with(".xml");
    }
    false
}

fn is_ppt_part(name: &str) -> bool {
    if !name.starts_with("ppt/") || !name.ends_with(".xml") {
        return false;
    }
    let base = name.rsplit('/').next().unwrap_or(name);
    let dir = name.rsplit_once('/').map(|(d, _)| d).unwrap_or("");
    let stem = base.strip_suffix(".xml").unwrap_or(base);
    match dir {
        "ppt/slides" => stem.starts_with("slide") && stem[5..].chars().all(|c| c.is_ascii_digit()) && stem.len() > 5,
        "ppt/notesSlides" => stem.starts_with("notesSlide"),
        "ppt/slideLayouts" => stem.starts_with("slideLayout"),
        "ppt/slideMasters" => stem.starts_with("slideMaster"),
        "ppt/notesMasters" => stem.starts_with("notesMaster"),
        "ppt/handoutMasters" => stem.starts_with("handoutMaster"),
        _ => false,
    }
}

/// Scan a package byte buffer.
pub fn scan_package(bytes: &[u8]) -> Result<ScanReport, ConvertError> {
    let parts = read_package(bytes)?;
    let format = package_format(&parts)
        .ok_or_else(|| ConvertError::new("package is neither a .docx nor a .pptx"))?
        .to_string();
    let store = parse_store(&parts);
    let store_lookup: BTreeMap<String, StoreRecord> = store
        .iter()
        .map(|r| (r.id.clone(), r.clone()))
        .collect();
    let mut report = ScanReport {
        format: format.clone(),
        store_records: store.len(),
        store,
        ..Default::default()
    };
    for (name, data) in &parts {
        let include = if format == "docx" { is_word_part(name) } else { is_ppt_part(name) };
        if !include {
            continue;
        }
        let Ok(text) = String::from_utf8(data.clone()) else {
            report.warnings.push(format!("{} is not UTF-8", name));
            continue;
        };
        report.parts_scanned.push(name.clone());
        let ctx = PartContext {
            part: name.clone(),
            rels: load_rels(&parts, name),
            parts: &parts,
        };
        let result = if format == "docx" {
            scan_word_part(&ctx, &text, &mut report, &store_lookup)
        } else {
            scan_ppt_part(&ctx, &text, &mut report, &store_lookup)
        };
        if let Err(e) = result {
            report.warnings.push(e.0);
        }
    }
    report.own_count = report.own.len();
    report.legacy_count = report.legacy.len();
    Ok(report)
}

/// Scan a `.docx` or `.pptx` file on disk.
pub fn scan_path(path: impl AsRef<Path>) -> Result<ScanReport, ConvertError> {
    let path = path.as_ref();
    let bytes = std::fs::read(path)
        .map_err(|e| ConvertError::new(format!("cannot read {}: {}", path.display(), e)))?;
    scan_package(&bytes)
}
