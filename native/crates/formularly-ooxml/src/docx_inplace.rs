//! In-place conversion of legacy equations in `.docx` documents.
//!
//! The converter rewrites a document package without touching the surrounding
//! content, so prose, paragraph order and alignment stay as they were:
//!
//! * Word equations (`m:oMathPara` / `m:oMath`) become Formularly own OLE
//!   objects with an EMF picture at the same place in the paragraph;
//! * own equations written by earlier releases as a `w:object` whose picture
//!   is a PNG or SVG are upgraded to an EMF picture and a refreshed compound
//!   file;
//! * own equations written as a `w:drawing` picture (PNG or SVG media that
//!   carries the payload) become `w:object` OLE objects with EMF pictures.
//!
//! Content controls that wrapped an equation are unwrapped, and the legacy
//! `meq:` customXml store records are replaced by the canonical `feq:` store.
//! Inline equations are placed in a run lowered by `w:position`; display
//! equations are centred, and numbered display equations keep their centre and
//! right tab stops with their `SEQ` field.

use std::collections::{BTreeMap, BTreeSet};

use formularly_core::engine::MathEngine;
use formularly_picture::{render_picture, PictureOptions};
use roxmltree::{Document, Node};
use serde_json::{json, Map, Value};

use super::{
    ensure_compat_15, equation_object_xml_with_shapetype, find_existing_store, max_shape_number,
    write_store, DocxError, EquationPicture, OwnEquation, VML_SHAPETYPE,
};
use crate::ast::math_doc;
use crate::cfb;
use crate::chem::wrap_chemistry;
use crate::convert::{self, ConvertOptions as OmmlConvertOptions};
use crate::latex::to_latex;
use crate::object::{
    self, canonical_json, derive_render, embedding_part_name, media_part_name, seal_payload,
};
use crate::omml::collapse_function_runs;
use crate::opc::{
    self, relative_target, resolve_target, Relationships, CT_OLE_OBJECT, Package, RT_IMAGE,
    RT_OLE_OBJECT,
};
use crate::scan::{self, StoreRecord};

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

const W_NS: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const M_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/math";
const R_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const V_NS: &str = "urn:schemas-microsoft-com:vml";

/// Options for [`convert_in_place`].
#[derive(Debug, Clone)]
pub struct InPlaceOptions {
    /// Equation font size in points used for the EMF picture and the payload.
    pub font_size_pt: f64,
    /// Picture resolution recorded in the payload (`dpi`).
    pub dpi: f64,
    /// Equation colour as a CSS colour string.
    pub color: String,
    /// Fixed ISO-8601 timestamp for created/updated; the current UTC time when
    /// absent.
    pub timestamp: Option<String>,
    /// Revision number for equations that do not carry one.
    pub rev: i64,
}

impl Default for InPlaceOptions {
    fn default() -> Self {
        InPlaceOptions {
            font_size_pt: 12.0,
            dpi: 300.0,
            color: "#111827".to_string(),
            timestamp: None,
            rev: 1,
        }
    }
}

/// One equation converted by [`convert_in_place`].
#[derive(Debug, Clone)]
pub struct ConvertedEquationInfo {
    pub id: String,
    pub kind: String,
    pub numbered: bool,
    pub latex: String,
    /// Anchor the equation was converted from: `omml`, `object` or `picture`.
    pub source: String,
    pub rev: i64,
    pub media_part: String,
    pub embedding_part: String,
}

/// Summary returned by [`convert_in_place`].
#[derive(Debug, Clone, Default)]
pub struct InPlaceReport {
    pub converted: usize,
    pub equations: Vec<ConvertedEquationInfo>,
    pub warnings: Vec<String>,
    pub removed_parts: Vec<String>,
}

/// Result of an in-place conversion: the new package bytes and its report.
#[derive(Debug, Clone)]
pub struct InPlaceResult {
    pub bytes: Vec<u8>,
    pub report: InPlaceReport,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Anchor {
    Omml,
    Object,
    Picture,
}

#[derive(Debug, Clone)]
struct Candidate {
    start: usize,
    end: usize,
    anchor: Anchor,
    xml: String,
    display: bool,
    numbered: bool,
    seq_number: Option<i64>,
    id_hint: Option<String>,
    payload_hint: Option<Value>,
    shape_id: Option<String>,
    preserved_shapetype: Option<String>,
    old_media_part: Option<String>,
    old_svg_part: Option<String>,
    old_embedding_part: Option<String>,
    old_rel_ids: Vec<String>,
    paragraph: Option<(usize, usize)>,
    run: Option<(usize, usize)>,
}

fn local<'a>(node: &Node<'a, '_>) -> &'a str {
    node.tag_name().name()
}

fn ns<'a>(node: &Node<'a, '_>) -> &'a str {
    node.tag_name().namespace().unwrap_or("")
}

fn attr_local<'a>(node: &Node<'a, '_>, name: &str) -> Option<&'a str> {
    node.attributes()
        .find(|a| a.name() == name)
        .map(|a| a.value())
}

fn attr_r_id<'a>(node: &Node<'a, '_>) -> Option<&'a str> {
    node.attributes()
        .find(|a| a.name() == "id" && a.namespace() == Some(R_NS))
        .map(|a| a.value())
        .or_else(|| node.attributes().find(|a| a.name() == "embed" && a.namespace() == Some(R_NS)).map(|a| a.value()))
}

fn is_element(node: &Node<'_, '_>, ns_uri: &str, name: &str) -> bool {
    node.is_element() && local(node) == name && ns(node) == ns_uri
}

fn is_word_part(name: &str) -> bool {
    if name == "word/document.xml"
        || name == "word/footnotes.xml"
        || name == "word/endnotes.xml"
        || name == "word/comments.xml"
    {
        return true;
    }
    let base = name.rsplit('/').next().unwrap_or(name);
    let dir = name.rsplit_once('/').map(|(d, _)| d).unwrap_or("");
    dir == "word"
        && base.ends_with(".xml")
        && (base.starts_with("header") || base.starts_with("footer"))
}

fn rel_target(part_name: &str, rels: &Relationships, rid: &str) -> Option<String> {
    rels.items
        .iter()
        .find(|r| r.id == rid && r.target_mode.is_none())
        .map(|r| resolve_target(part_name, &r.target))
}

fn is_equation_sdt(node: &Node<'_, '_>) -> bool {
    if !is_element(node, W_NS, "sdt") {
        return false;
    }
    for d in node.descendants() {
        if !d.is_element() {
            continue;
        }
        let name = local(&d);
        if name == "alias" || name == "tag" {
            let val = attr_local(&d, "val").unwrap_or("").to_ascii_lowercase();
            if val.contains("quation")
                || val.contains("meq:")
                || val.contains("feq:")
                || val.contains("eqe:")
                || val.contains("eq_")
            {
                return true;
            }
        }
        if name == "oMath" || name == "oMathPara" {
            return true;
        }
        if name == "OLEObject" {
            let prog = attr_local(&d, "ProgID")
                .or_else(|| attr_local(&d, "progId"))
                .unwrap_or("");
            if prog.starts_with("Formularly.Equation") {
                return true;
            }
        }
        if name == "docPr" {
            let name = attr_local(&d, "name").unwrap_or("");
            let descr = attr_local(&d, "descr").unwrap_or("");
            if name.contains("Formularly Equation") || descr.contains("Formularly equation") {
                return true;
            }
        }
    }
    false
}

fn sdt_eq_id(node: &Node<'_, '_>) -> Option<String> {
    for anc in node.ancestors() {
        if is_element(&anc, W_NS, "sdt") {
            for d in anc.descendants() {
                if !d.is_element() {
                    continue;
                }
                if local(&d) == "tag" || local(&d) == "alias" {
                    if let Some(val) = attr_local(&d, "val") {
                        if let Some(id) = scan::find_eq_id(val) {
                            return Some(id);
                        }
                        if let Some(rest) = val.strip_prefix("meqnum_").or_else(|| val.strip_prefix("feqnum_")) {
                            let id = format!("eq_{rest}");
                            if object::is_valid_id(&id) {
                                return Some(id);
                            }
                        }
                    }
                }
            }
        }
    }
    None
}

fn paragraph_eq_id(para: &Node<'_, '_>) -> Option<String> {
    for d in para.descendants() {
        if d.is_element() && local(&d) == "bookmarkStart" {
            if let Some(name) = attr_local(&d, "name") {
                if let Some(id) = scan::find_eq_id(name) {
                    return Some(id);
                }
                for prefix in ["meqnum_", "meq_eq_", "feqnum_", "feq_eq_"] {
                    if let Some(core) = name.strip_prefix(prefix) {
                        let id = format!("eq_{core}");
                        if object::is_valid_id(&id) {
                            return Some(id);
                        }
                    }
                }
            }
        }
    }
    None
}

fn paragraph_has_seq(para: &Node<'_, '_>) -> bool {
    for d in para.descendants() {
        if !d.is_element() {
            continue;
        }
        if local(&d) == "instrText" {
            let text = node_text(&d);
            if text.contains("SEQ") {
                return true;
            }
        }
        if local(&d) == "fldSimple" {
            if attr_local(&d, "instr").map(|s| s.contains("SEQ")).unwrap_or(false) {
                return true;
            }
        }
    }
    false
}

fn paragraph_seq_number(para: &Node<'_, '_>) -> Option<i64> {
    let mut in_seq = false;
    let mut after_separate = false;
    for d in para.descendants() {
        if !d.is_element() {
            continue;
        }
        match local(&d) {
            "instrText" => {
                let text = node_text(&d);
                if text.contains("SEQ") {
                    in_seq = true;
                }
            }
            "fldChar" => {
                if in_seq {
                    match attr_local(&d, "fldCharType") {
                        Some("separate") => after_separate = true,
                        Some("end") => {
                            in_seq = false;
                            after_separate = false;
                        }
                        _ => {}
                    }
                }
            }
            "t" if in_seq && after_separate => {
                let text = node_text(&d);
                if let Ok(n) = text.trim().parse::<i64>() {
                    if n >= 1 {
                        return Some(n);
                    }
                }
            }
            _ => {}
        }
    }
    None
}

fn node_text(node: &Node<'_, '_>) -> String {
    node.children().filter_map(|c| c.text()).collect()
}

fn has_meaningful_text(text: &str) -> bool {
    text.chars()
        .any(|c| !c.is_whitespace() && !"()[]{}0123456789.,;:-–—".contains(c))
}

fn paragraph_has_other_text(para: &Node<'_, '_>, exclude: (usize, usize)) -> bool {
    for d in para.descendants() {
        if is_element(&d, W_NS, "t") {
            let range = d.range();
            if range.start >= exclude.0 && range.end <= exclude.1 {
                continue;
            }
            let text = node_text(&d);
            if has_meaningful_text(&text) {
                return true;
            }
        }
    }
    false
}

fn paragraph_has_tab_chars(para: &Node<'_, '_>) -> bool {
    para.descendants().any(|d| {
        is_element(&d, W_NS, "tab")
            && d.parent()
                .map(|p| is_element(&p, W_NS, "r"))
                .unwrap_or(false)
    })
}

fn classify_paragraph(
    para: &Node<'_, '_>,
    exclude: (usize, usize),
    payload_kind: Option<&str>,
) -> (bool, bool, Option<i64>) {
    let numbered = paragraph_has_seq(para);
    let other_text = paragraph_has_other_text(para, exclude);
    let seq_number = if numbered { paragraph_seq_number(para) } else { None };
    if numbered {
        return (true, true, seq_number);
    }
    if other_text {
        return (false, false, None);
    }
    // A paragraph that holds nothing but the equation is a display equation
    // unless the stored payload explicitly marks it inline.
    let display = payload_kind != Some("inline");
    let _ = paragraph_has_tab_chars(para);
    (display, false, None)
}

fn valid_payload_string(payload: &Value, key: &str) -> Option<String> {
    payload.get(key).and_then(Value::as_str).map(str::to_string)
}

fn payload_rev(payload: &Value) -> Option<i64> {
    payload.get("rev").and_then(Value::as_i64).filter(|v| *v >= 1)
}

fn payload_is_current(payload: &Value) -> bool {
    payload.get("format").and_then(Value::as_str) == Some(object::PAYLOAD_FORMAT)
        && payload.get("version").and_then(Value::as_i64) == Some(object::PAYLOAD_VERSION as i64)
        && payload.get("ast").map(|a| a.is_object()).unwrap_or(false)
        && payload.get("render").map(|r| r.is_object()).unwrap_or(false)
        && payload.get("hashes").map(|h| h.is_object()).unwrap_or(false)
}

fn normalize_source(source: Option<&str>, default: &str) -> String {
    match source {
        Some(s) if object::SOURCES.contains(&s) => s.to_string(),
        Some("omml") | Some("legacy") => "legacy-omml".to_string(),
        _ => default.to_string(),
    }
}

fn read_ole_payload(package: &Package, embedding_part: &str) -> Option<Value> {
    let bytes = package.get(embedding_part)?;
    if !cfb::is_cfb(bytes) {
        return None;
    }
    let cfb = cfb::read_cfb(bytes).ok()?;
    let stream = cfb.stream(scan::OLE_STREAM_NAME)?;
    let text = String::from_utf8_lossy(stream);
    serde_json::from_str::<Value>(text.trim()).ok()
}

fn read_picture_payload(package: &Package, media_part: &str) -> Option<Value> {
    let bytes = package.get(media_part)?;
    let lower = media_part.to_ascii_lowercase();
    if lower.ends_with(".png") {
        scan::extract_png_payload(bytes)
    } else if lower.ends_with(".svg") {
        scan::extract_svg_payload(bytes)
    } else {
        None
    }
}

fn find_node_by_range<'a, 'i>(doc: &'a Document<'i>, start: usize, end: usize) -> Option<Node<'a, 'i>> {
    doc.descendants()
        .find(|n| n.is_element() && n.range().start == start && n.range().end == end)
}

struct Edits {
    map: BTreeMap<(usize, usize), String>,
}

impl Edits {
    fn new() -> Self {
        Edits { map: BTreeMap::new() }
    }
    fn replace(&mut self, start: usize, end: usize, text: String) {
        self.map.entry((start, end)).or_insert(text);
    }
}

fn rewrite_node(
    node: &Node<'_, '_>,
    text: &str,
    edits: &Edits,
    unwrap: &BTreeSet<(usize, usize)>,
) -> String {
    let range = node.range();
    if let Some(replacement) = edits.map.get(&(range.start, range.end)) {
        return replacement.clone();
    }
    if node.is_element() && unwrap.contains(&(range.start, range.end)) {
        if let Some(content) = node
            .children()
            .find(|c| c.is_element() && local(c) == "sdtContent" && ns(c) == W_NS)
        {
            let mut out = String::new();
            for child in content.children() {
                out.push_str(&rewrite_node(&child, text, edits, unwrap));
            }
            return out;
        }
    }
    let children: Vec<Node<'_, '_>> = node.children().collect();
    if children.is_empty() {
        return text[range.start..range.end].to_string();
    }
    let mut out = String::new();
    let mut cursor = range.start;
    for child in &children {
        let cr = child.range();
        emit_span(&mut out, text, cursor, cr.start, &edits.map);
        out.push_str(&rewrite_node(child, text, edits, unwrap));
        cursor = cr.end;
    }
    emit_span(&mut out, text, cursor, range.end, &edits.map);
    out
}

fn emit_span(
    out: &mut String,
    text: &str,
    start: usize,
    end: usize,
    replacements: &BTreeMap<(usize, usize), String>,
) {
    if start >= end {
        return;
    }
    let mut pos = start;
    for ((rs, re), replacement) in replacements.range((start, 0)..(end, 0)) {
        if *rs < pos || *re > end {
            continue;
        }
        out.push_str(&text[pos..*rs]);
        out.push_str(replacement);
        pos = *re;
    }
    out.push_str(&text[pos..end]);
}

fn rewrite_document(
    text: &str,
    doc: &Document<'_>,
    edits: &Edits,
    unwrap: &BTreeSet<(usize, usize)>,
) -> String {
    rewrite_node(&doc.root_element(), text, edits, unwrap)
}

fn open_tag_end(text: &str, start: usize, end: usize) -> Option<usize> {
    let slice = &text[start..end];
    slice.find('>').map(|i| start + i + 1)
}

/// Ensure a display paragraph is centred.
fn add_center_edit(text: &str, para_start: usize, para_end: usize, doc: &Document<'_>, edits: &mut Edits) {
    let Some(para) = find_node_by_range(doc, para_start, para_end) else { return };
    let ppr = para
        .children()
        .find(|c| c.is_element() && local(c) == "pPr" && ns(c) == W_NS);
    match ppr {
        Some(ppr) => {
            let pr = ppr.range();
            let jc = ppr
                .children()
                .find(|c| c.is_element() && local(c) == "jc" && ns(c) == W_NS);
            match jc {
                Some(jc) => {
                    if attr_local(&jc, "val") != Some("center") {
                        edits.replace(jc.range().start, jc.range().end, "<w:jc w:val=\"center\"/>".to_string());
                    }
                }
                None => {
                    let raw = &text[pr.start..pr.end];
                    if let Some(close) = raw.rfind("</") {
                        let pos = pr.start + close;
                        edits.replace(pr.start, pr.end, format!("{}<w:jc w:val=\"center\"/>{}", &raw[..close], &raw[close..]));
                        let _ = pos;
                    }
                }
            }
        }
        None => {
            if let Some(open_end) = open_tag_end(text, para_start, para_end) {
                let open = &text[para_start..open_end];
                edits.replace(
                    para_start,
                    open_end,
                    format!("{}<w:pPr><w:jc w:val=\"center\"/></w:pPr>", open),
                );
            }
        }
    }
}

/// Lower an inline equation run to the text baseline, or drop the lowering for
/// a display equation.
fn add_run_position_edit(
    text: &str,
    run_start: usize,
    run_end: usize,
    position: i64,
    doc: &Document<'_>,
    edits: &mut Edits,
) {
    let Some(run) = find_node_by_range(doc, run_start, run_end) else { return };
    let rpr = run
        .children()
        .find(|c| c.is_element() && local(c) == "rPr" && ns(c) == W_NS);
    let existing = run.descendants().find(|d| d.is_element() && local(d) == "position" && ns(d) == W_NS);
    if let Some(pos_node) = existing {
        if position != 0 {
            edits.replace(
                pos_node.range().start,
                pos_node.range().end,
                format!("<w:position w:val=\"{position}\"/>"),
            );
        } else {
            edits.replace(pos_node.range().start, pos_node.range().end, String::new());
        }
        return;
    }
    if position == 0 {
        return;
    }
    match rpr {
        Some(rpr) => {
            let rr = rpr.range();
            let raw = &text[rr.start..rr.end];
            if let Some(close) = raw.rfind("</") {
                let replacement = format!(
                    "{}<w:position w:val=\"{position}\"/>{}</w:rPr>",
                    &raw[..close],
                    ""
                );
                let _ = replacement;
                // Insert the lowering before the closing tag, keeping the prefix.
                let close_tag = &raw[close..];
                let insert = format!("<w:position w:val=\"{position}\"/>");
                let path = format!("{}{}{}", &raw[..close], insert, close_tag);
                edits.replace(rr.start, rr.end, path);
            }
        }
        None => {
            if let Some(open_end) = open_tag_end(text, run_start, run_end) {
                let open = &text[run_start..open_end];
                edits.replace(
                    run_start,
                    open_end,
                    format!("{}<w:rPr><w:position w:val=\"{position}\"/></w:rPr>", open),
                );
            }
        }
    }
}

fn collect_candidates(
    part_name: &str,
    text: &str,
    doc: &Document<'_>,
    rels: &Relationships,
    package: &Package,
    store_lookup: &BTreeMap<String, StoreRecord>,
    mtef: &BTreeMap<String, Value>,
) -> Vec<Candidate> {
    let mut out: Vec<Candidate> = Vec::new();

    // Word equations (OMML).
    for node in doc.descendants() {
        if !node.is_element() || ns(&node) != M_NS {
            continue;
        }
        let name = local(&node);
        if name != "oMathPara" && name != "oMath" {
            continue;
        }
        if name == "oMath"
            && node
                .ancestors()
                .any(|a| a.is_element() && local(&a) == "oMathPara" && ns(&a) == M_NS)
        {
            continue;
        }
        let range = node.range();
        let xml = text[range.clone()].to_string();
        let para = node.ancestors().find(|a| is_element(a, W_NS, "p"));
        let (display, numbered, seq_number, paragraph_range) = match &para {
            Some(p) => {
                let (d, n, s) = classify_paragraph(p, (range.start, range.end), None);
                let d = name == "oMathPara" || d;
                (d, n, s, Some((p.range().start, p.range().end)))
            }
            None => (name == "oMathPara", false, None, None),
        };
        let run = node
            .parent()
            .filter(|p| is_element(p, W_NS, "r"))
            .map(|p| (p.range().start, p.range().end));
        let mut id_hint = sdt_eq_id(&node);
        if id_hint.is_none() {
            if let Some(p) = &para {
                id_hint = paragraph_eq_id(p);
            }
        }
        out.push(Candidate {
            start: range.start,
            end: range.end,
            anchor: Anchor::Omml,
            xml,
            display,
            numbered,
            seq_number,
            id_hint,
            payload_hint: None,
            shape_id: None,
            preserved_shapetype: None,
            old_media_part: None,
            old_svg_part: None,
            old_embedding_part: None,
            old_rel_ids: Vec::new(),
            paragraph: paragraph_range,
            run,
        });
    }

    // Legacy own OLE objects (`w:object` with a Formularly OLEObject).
    for node in doc.descendants() {
        if !is_element(&node, W_NS, "object") {
            continue;
        }
        let ole = node
            .descendants()
            .find(|d| d.is_element() && local(d) == "OLEObject");
        let Some(ole) = ole else { continue };
        let prog = attr_local(&ole, "ProgID")
            .or_else(|| attr_local(&ole, "progId"))
            .unwrap_or("");
        let shape = node
            .descendants()
            .find(|d| d.is_element() && local(d) == "shape" && ns(d) == V_NS);
        let imagedata = node
            .descendants()
            .find(|d| d.is_element() && local(d) == "imagedata");
        let ole_rid = attr_r_id(&ole).map(str::to_string);
        let image_rid = imagedata.and_then(|i| attr_r_id(&i)).map(str::to_string);
        let embedding_part = ole_rid
            .as_deref()
            .and_then(|rid| rel_target(part_name, rels, rid));
        let media_part = image_rid
            .as_deref()
            .and_then(|rid| rel_target(part_name, rels, rid));
        let math_payload = embedding_part
            .as_deref()
            .and_then(|part| mtef.get(part))
            .cloned();
        let mut is_formularly = prog.starts_with("Formularly.Equation");
        let ole_payload = embedding_part
            .as_deref()
            .and_then(|part| read_ole_payload(package, part));
        if !is_formularly {
            if let Some(part) = &embedding_part {
                if let Some(bytes) = package.get(part) {
                    if cfb::is_cfb(bytes) {
                        if let Ok(cfb) = cfb::read_cfb(bytes) {
                            if cfb.stream(scan::OLE_STREAM_NAME).is_some() {
                                is_formularly = true;
                            }
                        }
                    }
                }
            }
        }
        if !is_formularly && math_payload.is_none() {
            continue;
        }
        let media_ext = media_part
            .as_deref()
            .map(|p| p.rsplit('.').next().unwrap_or("").to_ascii_lowercase())
            .unwrap_or_default();
        let current_ole = ole_payload.as_ref().map(payload_is_current).unwrap_or(false);
        if (media_ext == "emf" || media_ext == "wmf") && current_ole {
            // Already a current own equation object.
            continue;
        }
        let range = node.range();
        let xml = text[range.clone()].to_string();
        let mut payload_hint = math_payload.or_else(|| ole_payload.clone());
        if payload_hint.is_none() {
            if let Some(part) = &media_part {
                payload_hint = read_picture_payload(package, part);
            }
        }
        let mut id_hint = sdt_eq_id(&node);
        if id_hint.is_none() {
            id_hint = shape
                .and_then(|s| attr_local(&s, "id"))
                .and_then(scan::find_eq_id);
        }
        if id_hint.is_none() {
            id_hint = attr_local(&ole, "ShapeID").and_then(scan::find_eq_id);
        }
        if id_hint.is_none() {
            id_hint = attr_local(&ole, "ObjectID").and_then(scan::find_eq_id);
        }
        if id_hint.is_none() {
            id_hint = embedding_part.as_deref().and_then(scan::find_eq_id);
        }
        if id_hint.is_none() {
            id_hint = media_part.as_deref().and_then(scan::find_eq_id);
        }
        if id_hint.is_none() {
            id_hint = payload_hint
                .as_ref()
                .and_then(|p| p.get("id"))
                .and_then(Value::as_str)
                .map(str::to_string);
        }
        if payload_hint.is_none() {
            if let Some(id) = &id_hint {
                if let Some(rec) = store_lookup.get(id) {
                    payload_hint = rec.payload.clone();
                }
            }
        }
        let payload_kind = payload_hint
            .as_ref()
            .and_then(|p| p.get("kind"))
            .and_then(Value::as_str)
            .map(str::to_string);
        let para = node.ancestors().find(|a| is_element(a, W_NS, "p"));
        let (display, numbered, seq_number, paragraph_range) = match &para {
            Some(p) => {
                let (d, n, s) = classify_paragraph(p, (range.start, range.end), payload_kind.as_deref());
                (d, n, s, Some((p.range().start, p.range().end)))
            }
            None => (payload_kind.as_deref() != Some("inline"), false, None, None),
        };
        let run = node
            .parent()
            .filter(|p| is_element(p, W_NS, "r"))
            .map(|p| (p.range().start, p.range().end));
        let preserved_shapetype = {
            let raw = &text[range.clone()];
            raw.find("<v:shapetype").and_then(|start| {
                raw[start..]
                    .find("</v:shapetype>")
                    .map(|rel| raw[start..start + rel + "</v:shapetype>".len()].to_string())
            })
        };
        let shape_id = shape
            .and_then(|s| attr_local(&s, "id").map(str::to_string))
            .or_else(|| attr_local(&ole, "ShapeID").map(str::to_string));
        let mut old_rel_ids = Vec::new();
        if let Some(rid) = &image_rid {
            old_rel_ids.push(rid.clone());
        }
        if let Some(rid) = &ole_rid {
            old_rel_ids.push(rid.clone());
        }
        out.push(Candidate {
            start: range.start,
            end: range.end,
            anchor: Anchor::Object,
            xml,
            display,
            numbered,
            seq_number,
            id_hint,
            payload_hint,
            shape_id,
            preserved_shapetype,
            old_media_part: media_part,
            old_svg_part: None,
            old_embedding_part: embedding_part,
            old_rel_ids,
            paragraph: paragraph_range,
            run,
        });
    }

    // Legacy picture anchors (`w:drawing` whose media carries a payload).
    for node in doc.descendants() {
        if !is_element(&node, W_NS, "drawing") {
            continue;
        }
        let range = node.range();
        let mut image_rid = None;
        let mut svg_rid = None;
        let mut docpr_name = String::new();
        let mut docpr_descr = String::new();
        for d in node.descendants() {
            if !d.is_element() {
                continue;
            }
            match local(&d) {
                "blip" => {
                    if let Some(rid) = attr_r_id(&d) {
                        image_rid = Some(rid.to_string());
                    }
                }
                "svgBlip" => {
                    if let Some(rid) = attr_r_id(&d) {
                        svg_rid = Some(rid.to_string());
                    }
                }
                "docPr" => {
                    docpr_name = attr_local(&d, "name").unwrap_or("").to_string();
                    docpr_descr = attr_local(&d, "descr").unwrap_or("").to_string();
                }
                _ => {}
            }
        }
        let media_part = image_rid
            .as_deref()
            .and_then(|rid| rel_target(part_name, rels, rid));
        let svg_part = svg_rid
            .as_deref()
            .and_then(|rid| rel_target(part_name, rels, rid));
        let mut payload_hint = media_part
            .as_deref()
            .and_then(|part| read_picture_payload(package, part));
        if payload_hint.is_none() {
            if let Some(part) = &svg_part {
                payload_hint = read_picture_payload(package, part);
            }
        }
        let mut id_hint = sdt_eq_id(&node);
        if id_hint.is_none() {
            id_hint = scan::find_eq_id(&docpr_descr).or_else(|| scan::find_eq_id(&docpr_name));
        }
        if id_hint.is_none() {
            id_hint = payload_hint
                .as_ref()
                .and_then(|p| p.get("id"))
                .and_then(Value::as_str)
                .map(str::to_string);
        }
        if id_hint.is_none() {
            id_hint = media_part.as_deref().and_then(scan::find_eq_id);
        }
        if payload_hint.is_none() {
            let hints_formularly = docpr_name.contains("Formularly") || docpr_descr.contains("Formularly");
            if !hints_formularly && id_hint.is_none() {
                continue;
            }
            if let Some(id) = &id_hint {
                if let Some(rec) = store_lookup.get(id) {
                    payload_hint = rec.payload.clone();
                }
            }
            if payload_hint.is_none() && !hints_formularly {
                continue;
            }
        }
        let payload_kind = payload_hint
            .as_ref()
            .and_then(|p| p.get("kind"))
            .and_then(Value::as_str)
            .map(str::to_string);
        let para = node.ancestors().find(|a| is_element(a, W_NS, "p"));
        let (display, numbered, seq_number, paragraph_range) = match &para {
            Some(p) => {
                let (d, n, s) = classify_paragraph(p, (range.start, range.end), payload_kind.as_deref());
                (d, n, s, Some((p.range().start, p.range().end)))
            }
            None => (payload_kind.as_deref() != Some("inline"), false, None, None),
        };
        let run = node
            .parent()
            .filter(|p| is_element(p, W_NS, "r"))
            .map(|p| (p.range().start, p.range().end));
        let mut old_rel_ids = Vec::new();
        if let Some(rid) = &image_rid {
            old_rel_ids.push(rid.clone());
        }
        if let Some(rid) = &svg_rid {
            old_rel_ids.push(rid.clone());
        }
        out.push(Candidate {
            start: range.start,
            end: range.end,
            anchor: Anchor::Picture,
            xml: text[range.clone()].to_string(),
            display,
            numbered,
            seq_number,
            id_hint,
            payload_hint,
            shape_id: None,
            preserved_shapetype: None,
            old_media_part: media_part,
            old_svg_part: svg_part,
            old_embedding_part: None,
            old_rel_ids,
            paragraph: paragraph_range,
            run,
        });
    }

    out.sort_by_key(|c| c.start);
    out
}

fn normalise_ast_children(children: Vec<Value>, display: bool) -> Value {
    let split = convert::split_nary_bodies(children);
    let collapsed = collapse_function_runs(split);
    let wrapped = wrap_chemistry(collapsed);
    math_doc(wrapped, display)
}

fn legacy_payload_parts(
    payload: &Value,
    display: bool,
    engine: &dyn MathEngine,
) -> Option<(Value, String)> {
    if let Some(omml) = payload.get("legacy_omml").and_then(Value::as_str) {
        if !omml.trim().is_empty() && omml.contains("oMath") {
            let opts = OmmlConvertOptions {
                kind: Some(if display { "display".to_string() } else { "inline".to_string() }),
                ..OmmlConvertOptions::default()
            };
            if let Ok(conv) = convert::convert_omml(omml, &opts) {
                return Some((conv.ast, conv.latex));
            }
        }
    }
    if let Some(ast) = payload.get("ast") {
        if let Some(children) = ast.get("children").and_then(Value::as_array) {
            if !children.is_empty() {
                let normalised = normalise_ast_children(children.clone(), display);
                let latex = to_latex(&normalised);
                let latex = if latex.is_empty() {
                    payload.get("latex").and_then(Value::as_str).unwrap_or("").to_string()
                } else {
                    latex
                };
                return Some((normalised, latex));
            }
        }
    }
    if let Some(latex) = payload.get("latex").and_then(Value::as_str) {
        if !latex.trim().is_empty() {
            if let Ok(parsed) = engine.parse_latex(latex) {
                let children = parsed.get("children").and_then(Value::as_array).cloned().unwrap_or_default();
                let normalised = normalise_ast_children(children, display);
                let rendered = to_latex(&normalised);
                let rendered = if rendered.is_empty() { latex.to_string() } else { rendered };
                return Some((normalised, rendered));
            }
        }
    }
    None
}

#[allow(clippy::too_many_arguments)]
fn build_equation_for_candidate(
    cand: &Candidate,
    engine: &dyn MathEngine,
    options: &InPlaceOptions,
    store_lookup: &BTreeMap<String, StoreRecord>,
    used_ids: &mut BTreeSet<String>,
) -> Result<OwnEquation, DocxError> {
    let kind = if cand.display { "display" } else { "inline" };
    let display = cand.display;
    let mut id_candidate = cand.id_hint.clone();
    let mut legacy_payload = cand.payload_hint.clone();
    if legacy_payload.is_none() {
        if let Some(id) = &id_candidate {
            if let Some(rec) = store_lookup.get(id) {
                legacy_payload = rec.payload.clone();
            }
        }
    }
    if id_candidate.is_none() {
        if let Some(id) = legacy_payload
            .as_ref()
            .and_then(|p| p.get("id"))
            .and_then(Value::as_str)
        {
            if object::is_valid_id(id) {
                id_candidate = Some(id.to_string());
            }
        }
    }
    let record = id_candidate.as_deref().and_then(|id| store_lookup.get(id));

    let (ast, latex, derived_id_seed) = match cand.anchor {
        Anchor::Omml => {
            let opts = OmmlConvertOptions {
                kind: Some(kind.to_string()),
                id: id_candidate.clone().filter(|id| object::is_valid_id(id)),
                timestamp: options.timestamp.clone(),
                rev: options.rev.max(1),
                source: "legacy-omml".to_string(),
                ..OmmlConvertOptions::default()
            };
            let wrapped = format!("<formularly-root {OMML_NS_DECLS}>{}</formularly-root>", cand.xml);
            let conv = convert::convert_omml(&wrapped, &opts)
                .map_err(|e| DocxError(format!("OMML conversion failed: {}", e.0)))?;
            let seed = format!("{}\n{}", canonical_json(&conv.ast).unwrap_or_default(), conv.latex);
            (conv.ast, conv.latex, seed)
        }
        Anchor::Object | Anchor::Picture => {
            let mut parts: Option<(Value, String)> = None;
            if let Some(payload) = &legacy_payload {
                parts = legacy_payload_parts(payload, display, engine);
            }
            if parts.is_none() {
                if let Some(rec) = record {
                    if let Some(payload) = &rec.payload {
                        parts = legacy_payload_parts(payload, display, engine);
                    }
                    if parts.is_none() {
                        if let Some(ast) = &rec.ast {
                            let wrapped = json!({"children": ast.get("children").cloned().unwrap_or(json!([]))});
                            parts = legacy_payload_parts(&wrapped, display, engine);
                        }
                    }
                    if parts.is_none() {
                        if let Some(latex) = &rec.latex {
                            let wrapped = json!({"latex": latex});
                            parts = legacy_payload_parts(&wrapped, display, engine);
                        }
                    }
                }
            }
            let Some((ast, latex)) = parts else {
                return Err(DocxError(format!(
                    "cannot read the stored equation payload in {}",
                    cand.id_hint.as_deref().unwrap_or("document")
                )));
            };
            let seed = format!("{}\n{}", canonical_json(&ast).unwrap_or_default(), latex);
            (ast, latex, seed)
        }
    };

    // Resolve the identifier, keeping a legacy id when it is valid and free.
    let mut id = match id_candidate {
        Some(id) if object::is_valid_id(&id) && !used_ids.contains(&id) => id,
        _ => {
            let mut seed = derived_id_seed.clone();
            let mut n = 1usize;
            loop {
                let derived = convert::derive_id(&seed);
                if !used_ids.contains(&derived) && !(n == 1 && store_lookup.contains_key(&derived)) {
                    break derived;
                }
                n += 1;
                seed = format!("{}\n#{n}", derived_id_seed);
            }
        }
    };
    if !object::is_valid_id(&id) {
        id = convert::derive_id(&format!("{id}"));
    }
    used_ids.insert(id.clone());

    let rev = legacy_payload
        .as_ref()
        .and_then(payload_rev)
        .or_else(|| record.and_then(|r| r.rev))
        .unwrap_or(options.rev.max(1))
        .max(1);
    let now = options.timestamp.clone().unwrap_or_else(convert::utc_now_iso);
    let created = legacy_payload
        .as_ref()
        .and_then(|p| valid_payload_string(p, "created"))
        .or_else(|| record.and_then(|r| r.created.clone()))
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| now.clone());
    let updated = legacy_payload
        .as_ref()
        .and_then(|p| valid_payload_string(p, "updated"))
        .or_else(|| record.and_then(|r| r.updated.clone()))
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| created.clone());
    let default_source = match cand.anchor {
        Anchor::Omml => "legacy-omml",
        Anchor::Object | Anchor::Picture => "import",
    };
    let source = legacy_payload
        .as_ref()
        .and_then(|p| p.get("source"))
        .and_then(Value::as_str)
        .map(|s| normalize_source(Some(s), default_source))
        .unwrap_or_else(|| default_source.to_string());

    // Numbering: keep an explicit SEQ number from the paragraph or the old payload.
    let legacy_numbering = legacy_payload
        .as_ref()
        .and_then(|p| p.get("numbering"))
        .filter(|n| n.as_object().map(|o| o.get("enabled").and_then(Value::as_bool) != Some(false)).unwrap_or(false));
    let numbered = cand.numbered || legacy_numbering.is_some();
    let numbering = if numbered {
        let value = cand
            .seq_number
            .or_else(|| legacy_numbering.and_then(|n| n.get("value").and_then(Value::as_i64)))
            .unwrap_or(1)
            .max(1);
        let template = legacy_numbering
            .and_then(|n| n.get("template"))
            .and_then(Value::as_str)
            .filter(|t| t.contains("{n}") || t.contains("{counter}"))
            .unwrap_or("({n})")
            .to_string();
        Some(json!({
            "enabled": true,
            "value": value,
            "template": template,
            "seq_name": "Equation",
        }))
    } else {
        None
    };

    let style = json!({
        "size_pt": options.font_size_pt,
        "color": options.color,
    });

    // First render pass establishes the geometry recorded in the payload.
    let picture_opts = |payload: Option<String>| PictureOptions {
        font_size_pt: options.font_size_pt,
        dpi: options.dpi,
        color: options.color.clone(),
        payload,
        sizes: None,
        spacing: None,
    };
    let pic0 = render_picture(engine, &ast, &picture_opts(None))
        .map_err(|e| DocxError(format!("equation picture: {e}")))?;
    let dpi_int = if options.dpi > 0.0 { options.dpi.round() as i64 } else { 300 };
    let render = derive_render(
        pic0.width_pt,
        pic0.height_pt,
        pic0.depth_pt,
        options.font_size_pt,
        dpi_int,
        &options.color,
    );

    let build_payload = |render: &Value| -> Result<(Value, String), DocxError> {
        let mut map = Map::new();
        map.insert("format".into(), json!(object::PAYLOAD_FORMAT));
        map.insert("version".into(), json!(object::PAYLOAD_VERSION));
        map.insert("id".into(), json!(id));
        map.insert("rev".into(), json!(rev));
        map.insert("kind".into(), json!(kind));
        map.insert("source".into(), json!(source));
        map.insert("created".into(), json!(created));
        map.insert("updated".into(), json!(updated));
        map.insert("ast".into(), ast.clone());
        map.insert("latex".into(), json!(latex));
        map.insert("style".into(), style.clone());
        map.insert("render".into(), render.clone());
        if let Some(num) = &numbering {
            map.insert("numbering".into(), num.clone());
        }
        let mut payload = Value::Object(map);
        seal_payload(&mut payload).map_err(|e| DocxError(format!("equation payload: {e}")))?;
        let canonical = canonical_json(&payload).map_err(|e| DocxError(format!("equation payload: {e}")))?;
        Ok((payload, canonical))
    };

    let (payload, canonical) = build_payload(&render)?;
    let pic1 = render_picture(engine, &ast, &picture_opts(Some(canonical)))
        .map_err(|e| DocxError(format!("equation picture: {e}")))?;
    let (payload, _canonical) = if (pic1.width_pt - pic0.width_pt).abs() > 1e-6
        || (pic1.height_pt - pic0.height_pt).abs() > 1e-6
        || (pic1.depth_pt - pic0.depth_pt).abs() > 1e-6
    {
        let render = derive_render(
            pic1.width_pt,
            pic1.height_pt,
            pic1.depth_pt,
            options.font_size_pt,
            dpi_int,
            &options.color,
        );
        let (payload, canonical) = build_payload(&render)?;
        let pic2 = render_picture(engine, &ast, &picture_opts(Some(canonical)))
            .map_err(|e| DocxError(format!("equation picture: {e}")))?;
        let _ = pic2;
        (payload, String::new())
    } else {
        (payload, String::new())
    };

    OwnEquation::new(payload, EquationPicture::emf(pic1.emf)).map_err(DocxError::from)
}

/// Convert every legacy equation in a `.docx` package to Formularly's own
/// OLE equation objects and return the rewritten package.
///
/// Surrounding paragraph text, order, alignment and fields stay untouched;
/// content controls around equations are unwrapped and the legacy `meq:` store
/// is replaced by the canonical `feq:` store.
pub fn convert_in_place(
    document_bytes: &[u8],
    engine: &dyn MathEngine,
    options: &InPlaceOptions,
) -> Result<InPlaceResult, DocxError> {
    convert_in_place_with_mtef(document_bytes, engine, options, &BTreeMap::new())
}

/// Like [`convert_in_place`], also converting `Equation.DSMT4` OLE
/// objects whose converted Formularly payloads are supplied keyed by their
/// embedding part name.
pub fn convert_in_place_with_mtef(
    document_bytes: &[u8],
    engine: &dyn MathEngine,
    options: &InPlaceOptions,
    mtef: &BTreeMap<String, Value>,
) -> Result<InPlaceResult, DocxError> {
    let mut package = Package::from_bytes(document_bytes)?;
    let scan_report = scan::scan_package(document_bytes).map_err(|e| DocxError(e.0))?;
    if scan_report.format != "docx" {
        return Err(DocxError("in-place conversion expects a .docx package".to_string()));
    }
    let mut report = InPlaceReport::default();
    let mut store_lookup: BTreeMap<String, StoreRecord> = BTreeMap::new();
    let mut legacy_store_parts: BTreeSet<String> = BTreeSet::new();
    for rec in &scan_report.store {
        if rec.namespace == "meq" {
            legacy_store_parts.insert(rec.part.clone());
        }
        store_lookup.entry(rec.id.clone()).or_insert_with(|| rec.clone());
    }
    for name in package.names().to_vec() {
        let is_item = name.starts_with("customXml/")
            && name.ends_with(".xml")
            && !name.contains("/_rels/")
            && !name.contains("itemProps");
        if is_item {
            if let Some(text) = package.get_str(&name) {
                if text.contains("urn:openmath:eq:1") {
                    legacy_store_parts.insert(name);
                }
            }
        }
    }
    let existing_feq: Vec<Value> = find_existing_store(&package)
        .map(|(_, payloads)| payloads)
        .unwrap_or_default();

    let mut used_ids: BTreeSet<String> = BTreeSet::new();
    let mut next_shape_base: usize = 1;
    let mut obsolete_parts: BTreeSet<String> = BTreeSet::new();
    let mut new_payloads: Vec<Value> = Vec::new();

    let mut part_names: Vec<String> = package
        .names()
        .to_vec()
        .into_iter()
        .filter(|n| is_word_part(n))
        .collect();
    // The main document first so its shape numbering starts from its own ids.
    part_names.sort_by_key(|n| if n == "word/document.xml" { 0 } else { 1 });

    for part_name in part_names {
        let Some(text) = package.get_str(&part_name).map(str::to_string) else { continue };
        let has_mtef = !mtef.is_empty() && text.contains("OLEObject");
        if !text.contains("<m:oMath") && !text.contains("Formularly") && !text.contains("formularly") && !has_mtef {
            continue;
        }
        let doc = Document::parse(&text).map_err(|e| DocxError(format!("invalid XML in {part_name}: {e}")))?;
        let mut rels = package.relationships(&part_name)?;
        let mut edits = Edits::new();
        let mut unwrap: BTreeSet<(usize, usize)> = BTreeSet::new();
        for node in doc.descendants() {
            if node.is_element() && is_equation_sdt(&node) {
                unwrap.insert((node.range().start, node.range().end));
            }
        }
        let candidates = collect_candidates(&part_name, &text, &doc, &rels, &package, &store_lookup, mtef);
        if candidates.is_empty() && unwrap.is_empty() {
            let _ = next_shape_base;
            continue;
        }
        if next_shape_base == 1 {
            next_shape_base = max_shape_number(&text) + 1;
        }
        let mut next_shape = next_shape_base;
        let mut has_shapetype = text.contains("_x0000_t75");
        let mut old_rel_ids: Vec<String> = Vec::new();
        for cand in &candidates {
            let eq = match build_equation_for_candidate(cand, engine, options, &store_lookup, &mut used_ids) {
                Ok(eq) => eq,
                Err(error) => {
                    report.warnings.push(format!("{part_name}: {error}"));
                    continue;
                }
            };
            let id = eq.id().to_string();
            let ext = eq.picture().format.extension().to_string();
            let media_part = media_part_name(&id, &ext);
            let embed_part = embedding_part_name(&id);
            package.set(&media_part, eq.picture().bytes.clone());
            package.ensure_default(&ext, eq.picture().format.content_type());
            let blob = cfb::build_equation_ole(eq.canonical_json(), Some(&eq.picture().bytes))?;
            package.set(&embed_part, blob);
            package.ensure_override(&embed_part, CT_OLE_OBJECT);
            package.ensure_default("bin", CT_OLE_OBJECT);
            let image_rid = rels.ensure(RT_IMAGE, &relative_target(&part_name, &media_part));
            let ole_rid = rels.ensure(RT_OLE_OBJECT, &relative_target(&part_name, &embed_part));
            let shape_id = cand.shape_id.clone().unwrap_or_else(|| {
                let s = format!("_x0000_i{}", next_shape);
                next_shape += 1;
                s
            });
            let shapetype_xml = if let Some(st) = &cand.preserved_shapetype {
                has_shapetype = true;
                st.clone()
            } else if !has_shapetype {
                has_shapetype = true;
                VML_SHAPETYPE.to_string()
            } else {
                String::new()
            };
            let object_xml = equation_object_xml_with_shapetype(
                &eq,
                &shape_id,
                &image_rid,
                &ole_rid,
                &shapetype_xml,
            );
            let position = if eq.kind() == "inline" || cand.numbered {
                eq.metrics().baseline_half_points
            } else {
                0
            };
            let in_run = cand.run.is_some();
            let replacement = if in_run {
                object_xml
            } else if position != 0 {
                format!("<w:r><w:rPr><w:position w:val=\"{position}\"/></w:rPr>{object_xml}</w:r>")
            } else {
                format!("<w:r>{object_xml}</w:r>")
            };
            edits.replace(cand.start, cand.end, replacement);
            if eq.kind() == "display" && !cand.numbered {
                if let Some((ps, pe)) = cand.paragraph {
                    add_center_edit(&text, ps, pe, &doc, &mut edits);
                }
            }
            if let Some((rs, re)) = cand.run {
                add_run_position_edit(&text, rs, re, position, &doc, &mut edits);
            }
            for old in [
                cand.old_media_part.clone(),
                cand.old_svg_part.clone(),
                cand.old_embedding_part.clone(),
            ]
            .into_iter()
            .flatten()
            {
                if old != media_part && old != embed_part {
                    obsolete_parts.insert(old);
                }
            }
            for rid in &cand.old_rel_ids {
                if *rid != image_rid && *rid != ole_rid {
                    old_rel_ids.push(rid.clone());
                }
            }
            // Earlier releases also stored an auxiliary SVG picture beside the
            // PNG/Object anchor; drop every media part named after this id.
            let core = object::id_core(&id).to_string();
            for rel in rels.items.clone() {
                if rel.target_mode.is_some() {
                    continue;
                }
                let resolved = resolve_target(&part_name, &rel.target);
                if resolved == media_part || resolved == embed_part {
                    continue;
                }
                let file = resolved.rsplit('/').next().unwrap_or("");
                if file.contains(&core) && (resolved.starts_with("word/media/") || resolved.contains("/media/")) {
                    if !old_rel_ids.contains(&rel.id) {
                        old_rel_ids.push(rel.id.clone());
                    }
                    obsolete_parts.insert(resolved);
                }
            }
            new_payloads.push(eq.payload().clone());
            report.equations.push(ConvertedEquationInfo {
                id: id.clone(),
                kind: eq.kind().to_string(),
                numbered: eq.payload().get("numbering").is_some(),
                latex: eq.payload().get("latex").and_then(Value::as_str).unwrap_or("").to_string(),
                source: if cand
                    .payload_hint
                    .as_ref()
                    .and_then(|payload| payload.get("extra"))
                    .and_then(|extra| extra.get("mtef"))
                    .is_some()
                {
                    "mtef".to_string()
                } else {
                    match cand.anchor {
                        Anchor::Omml => "omml".to_string(),
                        Anchor::Object => "object".to_string(),
                        Anchor::Picture => "picture".to_string(),
                    }
                },
                rev: eq.rev(),
                media_part: media_part.clone(),
                embedding_part: embed_part.clone(),
            });
        }
        let new_text = rewrite_document(&text, &doc, &edits, &unwrap);
        for rid in old_rel_ids {
            if !new_text.contains(&format!("\"{rid}\"")) {
                rels.items.retain(|r| r.id != rid);
            }
        }
        if new_text != text {
            package.set(&part_name, new_text.into_bytes());
        }
        package.set_relationships(&part_name, &rels);
    }

    // Remove legacy `meq:` store parts and their props/relationships before
    // writing the canonical store so the free customXml slot can be reused.
    let mut legacy_removed: BTreeSet<String> = BTreeSet::new();
    for part in &legacy_store_parts {
        let index = part
            .strip_prefix("customXml/item")
            .and_then(|rest| rest.strip_suffix(".xml"))
            .and_then(|n| n.parse::<usize>().ok());
        let mut related = vec![part.clone()];
        if let Some(index) = index {
            related.push(format!("customXml/itemProps{index}.xml"));
            related.push(format!("customXml/_rels/item{index}.xml.rels"));
        }
        for name in &related {
            if package.remove(name).is_some() {
                report.removed_parts.push(name.clone());
            }
            legacy_removed.insert(name.clone());
        }
    }

    // Drop the legacy store references before writing the canonical store so
    // the store part name can be reused cleanly.
    if !legacy_removed.is_empty() {
        if let Some(mut content_types) = package.get_str("[Content_Types].xml").map(str::to_string) {
            for part in &legacy_removed {
                content_types = remove_content_type_override(&content_types, part);
            }
            package.set("[Content_Types].xml", content_types.into_bytes());
        }
        prune_relationships(&mut package, &legacy_removed)?;
    }

    // Write the canonical equation store.
    let mut merged = existing_feq.clone();
    for payload in &new_payloads {
        let id = payload.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        if let Some(pos) = merged
            .iter()
            .position(|p| p.get("id").and_then(Value::as_str) == Some(id.as_str()) && !id.is_empty())
        {
            merged[pos] = payload.clone();
        } else {
            merged.push(payload.clone());
        }
    }
    let mut doc_rels = package.relationships("word/document.xml")?;
    if !merged.is_empty() {
        write_store(&mut package, &mut doc_rels, &merged)?;
        package.set_relationships("word/document.xml", &doc_rels);
    }

    // Drop the superseded media/embedding parts, their relationships and their
    // content-type overrides.
    if !obsolete_parts.is_empty() {
        prune_relationships(&mut package, &obsolete_parts)?;
        for part in &obsolete_parts {
            package.remove(part);
        }
        if let Some(mut content_types) = package.get_str("[Content_Types].xml").map(str::to_string) {
            for part in &obsolete_parts {
                content_types = remove_content_type_override(&content_types, part);
            }
            package.set("[Content_Types].xml", content_types.into_bytes());
        }
    }
    let mut removed_list: Vec<String> = obsolete_parts.iter().cloned().collect();
    removed_list.sort();
    report.removed_parts.extend(removed_list.iter().cloned());
    report.removed_parts.sort();
    report.removed_parts.dedup();

    ensure_compat_15(&mut package)?;
    report.converted = report.equations.len();
    let bytes = package.to_bytes().map_err(DocxError::from)?;
    Ok(InPlaceResult { bytes, report })
}

fn prune_relationships(package: &mut Package, removed: &BTreeSet<String>) -> Result<(), DocxError> {
    let mut sources: Vec<String> = Vec::new();
    for name in package.names() {
        if name.ends_with(".rels") {
            if let Some(source) = opc::source_of_rels(name) {
                if !source.is_empty() && !sources.contains(&source) {
                    sources.push(source);
                }
            }
        }
    }
    for source in sources {
        let mut rels = package.relationships(&source)?;
        let before = rels.items.len();
        rels.items.retain(|rel| {
            if rel.target_mode.is_some() {
                return true;
            }
            !removed.contains(&resolve_target(&source, &rel.target))
        });
        if rels.items.len() != before {
            package.set_relationships(&source, &rels);
        }
    }
    Ok(())
}

fn remove_content_type_override(content_types: &str, part: &str) -> String {
    let needle = format!("PartName=\"/{part}\"");
    let mut out = String::with_capacity(content_types.len());
    let mut cursor = 0usize;
    while let Some(found) = content_types[cursor..].find("<Override ") {
        let start = cursor + found;
        let Some(rel_end) = content_types[start..].find("/>") else { break };
        let end = start + rel_end + 2;
        let tag = &content_types[start..end];
        if !tag.contains(&needle) {
            out.push_str(&content_types[cursor..end]);
        } else {
            out.push_str(&content_types[cursor..start]);
        }
        cursor = end;
    }
    out.push_str(&content_types[cursor..]);
    out
}
