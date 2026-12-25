//! Document packages: own-equation `.docx`, `.pptx` and `.odt` writers and readers.
//!
//! Documents are built from the blank office templates kept with the document
//! services so styles, theme and page setup stay standard. Equations are
//! embedded as Formularly's own objects: a sharp picture whose PNG text chunks
//! and customXml record carry the canonical equation payload, with no Word
//! equation markup unless the caller explicitly asks for Word equations.

use crate::args::{CliError, CliResult};
use crate::payload::{
    add_png_metadata, canonical_json, decorate_svg, png_payload, xml_escape_attr,
    xml_escape_text, BuiltEquation, PAYLOAD_FORMAT,
};
use serde_json::{json, Value};
use std::io::{Cursor, Read, Write};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipArchive, ZipWriter};

const BLANK_DOCX: &[u8] = include_bytes!("../../../../equation_editor/eqbridge/templates/blank.docx");
const BLANK_PPTX: &[u8] = include_bytes!("../../../../equation_editor/eqbridge/templates/blank.pptx");

pub const MEQ_NS: &str = "urn:openmath:eq:1";
pub const FEQ_NS: &str = "urn:formularly:equation:1";
pub const DS_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/customXml";
pub const RT_CUSTOM_XML: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml";
pub const RT_CUSTOM_XML_PROPS: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps";
pub const RT_IMAGE: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image";
pub const CT_CUSTOM_XML_PROPS: &str =
    "application/vnd.openxmlformats-officedocument.customXmlProperties+xml";

pub const EMU_PER_PT: f64 = 12700.0;
pub const TWIPS_PER_PT: f64 = 20.0;

/// One equation ready to be written into a document.
#[derive(Debug, Clone)]
pub struct ExportEquation {
    pub built: BuiltEquation,
    /// Optional Word equation markup, used only when Word equations are
    /// explicitly requested or when converting own objects to Word equations.
    pub word_xml: Option<String>,
}

/// Ordered zip archive contents.
#[derive(Debug, Clone, Default)]
pub struct Package {
    entries: Vec<(String, Vec<u8>)>,
}

impl Package {
    pub fn from_bytes(bytes: &[u8]) -> CliResult<Package> {
        let mut archive = ZipArchive::new(Cursor::new(bytes))
            .map_err(|error| CliError::failure(format!("cannot open package: {error}")))?;
        let mut entries = Vec::new();
        for index in 0..archive.len() {
            let mut file = archive
                .by_index(index)
                .map_err(|error| CliError::failure(format!("cannot read package entry: {error}")))?;
            if file.is_dir() {
                continue;
            }
            let mut data = Vec::new();
            file.read_to_end(&mut data)
                .map_err(|error| CliError::failure(format!("cannot read {}: {error}", file.name())))?;
            entries.push((file.name().to_string(), data));
        }
        Ok(Package { entries })
    }

    pub fn to_bytes(&self) -> CliResult<Vec<u8>> {
        let mut writer = ZipWriter::new(Cursor::new(Vec::new()));
        for (name, data) in &self.entries {
            let method = if name == "mimetype" {
                CompressionMethod::Stored
            } else {
                CompressionMethod::Deflated
            };
            let options = SimpleFileOptions::default()
                .compression_method(method)
                .last_modified_time(zip::DateTime::default());
            writer
                .start_file(name.as_str(), options)
                .map_err(|error| CliError::failure(format!("cannot write {name}: {error}")))?;
            writer
                .write_all(data)
                .map_err(|error| CliError::failure(format!("cannot write {name}: {error}")))?;
        }
        let cursor = writer
            .finish()
            .map_err(|error| CliError::failure(format!("cannot finish package: {error}")))?;
        Ok(cursor.into_inner())
    }

    pub fn names(&self) -> Vec<String> {
        self.entries.iter().map(|(name, _)| name.clone()).collect()
    }

    pub fn contains(&self, name: &str) -> bool {
        self.entries.iter().any(|(entry, _)| entry == name)
    }

    pub fn get(&self, name: &str) -> Option<&[u8]> {
        self.entries
            .iter()
            .find(|(entry, _)| entry == name)
            .map(|(_, data)| data.as_slice())
    }

    pub fn get_str(&self, name: &str) -> Option<String> {
        self.get(name).map(|data| String::from_utf8_lossy(data).to_string())
    }

    pub fn set(&mut self, name: &str, data: Vec<u8>) {
        if let Some(entry) = self.entries.iter_mut().find(|(entry, _)| entry == name) {
            entry.1 = data;
        } else {
            self.entries.push((name.to_string(), data));
        }
    }

    pub fn set_str(&mut self, name: &str, text: &str) {
        self.set(name, text.as_bytes().to_vec());
    }

    pub fn remove(&mut self, name: &str) {
        self.entries.retain(|(entry, _)| entry != name);
    }
}

/// Wrap text in a CDATA section, splitting any embedded terminator.
fn cdata(text: &str) -> String {
    format!("<![CDATA[{}]]>", text.replace("]]>", "]]]]><![CDATA[>"))
}

/// Remove CDATA markers and decode basic XML entities from element text.
pub fn xml_text_content(raw: &str) -> String {
    let mut text = raw.trim().to_string();
    if let Some(start) = text.find("<![CDATA[") {
        let rest = &text[start + 9..];
        if let Some(end) = rest.find("]]>") {
            return rest[..end].to_string();
        }
    }
    text = text
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&apos;", "'")
        .replace("&amp;", "&");
    text
}

/// Extract an attribute value from an XML start tag.
pub fn xml_attr(tag: &str, name: &str) -> Option<String> {
    let needle = format!("{name}=\"");
    let start = tag.find(&needle)? + needle.len();
    let rest = &tag[start..];
    let end = rest.find('"')?;
    Some(
        rest[..end]
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", "\"")
            .replace("&apos;", "'")
            .replace("&amp;", "&"),
    )
}

/// Serialise the Formularly equation store for `customXml/item1.xml`.
pub fn store_xml(payloads: &[Value]) -> String {
    let generator = format!("Formularly {}", formularly_core::PRODUCT_VERSION);
    match formularly_core::store::build_store_xml(payloads, None, &generator) {
        Ok(text) => text,
        Err(_) => {
            // Fallback: minimal store that still carries every payload.
            let mut out = String::from(
                "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n",
            );
            out.push_str(&format!(
                "<feq:equations xmlns:feq=\"{FEQ_NS}\" version=\"1\" generator=\"{}\" generator-note=\"fallback\">",
                xml_escape_attr(&generator)
            ));
            for payload in payloads {
                let id = payload.get("id").and_then(Value::as_str).unwrap_or("");
                out.push_str(&format!(
                    "<feq:equation id=\"{}\" rev=\"{}\" kind=\"{}\" source=\"{}\"><feq:payload>{}</feq:payload></feq:equation>",
                    xml_escape_attr(id),
                    payload.get("rev").and_then(Value::as_u64).unwrap_or(1),
                    xml_escape_attr(payload.get("kind").and_then(Value::as_str).unwrap_or("display")),
                    xml_escape_attr(payload.get("source").and_then(Value::as_str).unwrap_or("import")),
                    cdata(&canonical_json(payload))
                ));
            }
            out.push_str("</feq:equations>\n");
            out
        }
    }
}

pub fn item_props_xml() -> String {
    formularly_core::store::build_item_props_xml(
        Some("{7B6E4E1C-2A4F-4C9D-9E63-1B6F0F1A0C21}"),
        formularly_core::constants::FEO_NS,
    )
}

pub fn item_rels_xml() -> String {
    "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps\" Target=\"itemProps1.xml\"/></Relationships>".to_string()
}

/// Find the element text of the first `<prefix:local ...>...</prefix:local>`.
fn child_text(xml: &str, local: &str) -> Option<String> {
    let open_prefix = format!("<meq:{local}");
    let start = xml.find(&open_prefix)?;
    let open_end = xml[start..].find('>')? + start;
    if xml[start..=open_end].ends_with("/>") {
        return Some(String::new());
    }
    let close = format!("</meq:{local}>");
    let close_start = xml[open_end..].find(&close)? + open_end;
    Some(xml_text_content(&xml[open_end + 1..close_start]))
}

/// Read every equation record from a customXml store part.
pub fn parse_store(xml: &str) -> Vec<Value> {
    // Native `<feq:equations>` stores (and upgraded legacy stores) parse with
    // the shared store reader; fall back to the tolerant local parser for
    // partial or hand-written documents.
    if let Ok(data) = formularly_core::store::parse_store_xml(xml) {
        if !data.equations.is_empty() {
            return data.equations;
        }
    }
    parse_store_legacy(xml)
}

fn parse_store_legacy(xml: &str) -> Vec<Value> {
    let xml = &xml.replace("<feq:", "<meq:").replace("</feq:", "</meq:");
    let mut records = Vec::new();
    let mut cursor = 0usize;
    while let Some(found) = xml[cursor..].find("<meq:equation") {
        let start = cursor + found;
        let Some(open_rel) = xml[start..].find('>') else { break };
        let open_end = start + open_rel;
        let open_tag = &xml[start..=open_end];
        if open_tag.ends_with("/>") {
            cursor = open_end + 1;
            continue;
        }
        let Some(close_rel) = xml[open_end..].find("</meq:equation>") else { break };
        let close_start = open_end + close_rel;
        let body = &xml[open_end + 1..close_start];
        cursor = close_start + "</meq:equation>".len();

        let payload_text = child_text(body, "payload").unwrap_or_default();
        let mut payload: Option<Value> = if payload_text.trim().is_empty() {
            None
        } else {
            serde_json::from_str::<Value>(&payload_text).ok()
        };
        if payload.is_none() {
            let mut map = serde_json::Map::new();
            map.insert("format".to_string(), json!(PAYLOAD_FORMAT));
            if let Some(id) = xml_attr(open_tag, "id") {
                map.insert("id".to_string(), json!(id));
            }
            if let Some(kind) = xml_attr(open_tag, "kind") {
                map.insert("kind".to_string(), json!(kind));
            }
            if let Some(rev) = xml_attr(open_tag, "rev").and_then(|v| v.parse::<i64>().ok()) {
                map.insert("rev".to_string(), json!(rev));
            }
            if let Some(source) = xml_attr(open_tag, "source") {
                map.insert("source".to_string(), json!(source));
            }
            if let Some(latex) = child_text(body, "latex") {
                map.insert("latex".to_string(), json!(latex));
            }
            if let Some(ast) = child_text(body, "ast").and_then(|text| serde_json::from_str::<Value>(&text).ok()) {
                map.insert("ast".to_string(), ast);
            }
            if let Some(style) = child_text(body, "style").and_then(|text| serde_json::from_str::<Value>(&text).ok()) {
                map.insert("style".to_string(), style);
            }
            if let Some(rendered) = child_text(body, "rendered").and_then(|text| serde_json::from_str::<Value>(&text).ok()) {
                map.insert("rendered".to_string(), rendered);
            }
            payload = Some(Value::Object(map));
        }
        if let Some(mut value) = payload {
            if let Some(object) = value.as_object_mut() {
                if !object.contains_key("id") {
                    if let Some(id) = xml_attr(open_tag, "id") {
                        object.insert("id".to_string(), json!(id));
                    }
                }
                if !object.contains_key("rev") {
                    if let Some(rev) = xml_attr(open_tag, "rev").and_then(|v| v.parse::<i64>().ok()) {
                        object.insert("rev".to_string(), json!(rev));
                    }
                }
                if !object.contains_key("kind") {
                    if let Some(kind) = xml_attr(open_tag, "kind") {
                        object.insert("kind".to_string(), json!(kind));
                    }
                }
            }
            records.push(value);
        }
    }
    records
}

/// Find the equation store part in a package (`customXml/item*.xml`).
pub fn find_store_part(package: &Package) -> Option<String> {
    let mut candidates: Vec<String> = package
        .names()
        .into_iter()
        .filter(|name| {
            name.starts_with("customXml/")
                && name.ends_with(".xml")
                && !name.contains("/_rels/")
                && !name.contains("itemProps")
        })
        .collect();
    candidates.sort();
    for name in candidates {
        if let Some(text) = package.get_str(&name) {
            if text.contains("<meq:equations") || text.contains(":equations") {
                return Some(name);
            }
        }
    }
    None
}

/// Read all equation payloads from the store part of a package.
pub fn read_store(package: &Package) -> Vec<Value> {
    if let Some(part) = find_store_part(package) {
        if let Some(text) = package.get_str(&part) {
            return parse_store(&text);
        }
    }
    Vec::new()
}

fn next_relationship_id(rels_xml: &str) -> String {
    let mut max = 0u32;
    let mut cursor = 0usize;
    while let Some(found) = rels_xml[cursor..].find("Id=\"rId") {
        let start = cursor + found + 7;
        let rest = &rels_xml[start..];
        let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
        if let Ok(number) = digits.parse::<u32>() {
            if number > max {
                max = number;
            }
        }
        cursor = start;
    }
    format!("rId{}", max + 1)
}

pub fn ensure_default_content_type(content_types: &mut String, extension: &str, content_type: &str) {
    let needle = format!("Extension=\"{extension}\"");
    if !content_types.contains(&needle) {
        let insert = format!("<Default Extension=\"{extension}\" ContentType=\"{content_type}\"/>");
        // Insert inside the <Types> root element, after its opening tag.
        if let Some(root) = content_types.find("<Types") {
            if let Some(offset) = content_types[root..].find('>') {
                let pos = root + offset + 1;
                content_types.insert_str(pos, &insert);
                return;
            }
        }
    }
}

pub fn ensure_override_content_type(content_types: &mut String, part: &str, content_type: &str) {
    let needle = format!("PartName=\"/{part}\"");
    if !content_types.contains(&needle) {
        let insert = format!("<Override PartName=\"/{part}\" ContentType=\"{content_type}\"/>");
        if let Some(pos) = content_types.rfind("</Types>") {
            content_types.insert_str(pos, &insert);
        }
    }
}

pub fn add_relationship(rels_xml: &mut String, rel_type: &str, target: &str) -> String {
    let id = next_relationship_id(rels_xml);
    let insert = format!(
        "<Relationship Id=\"{id}\" Type=\"{rel_type}\" Target=\"{}\"/>",
        xml_escape_attr(target)
    );
    if let Some(pos) = rels_xml.rfind("</Relationships>") {
        rels_xml.insert_str(pos, &insert);
    }
    id
}

fn template_root_open(xml: &str, tag: &str) -> String {
    if let Some(start) = xml.find(&format!("<{tag}")) {
        if let Some(end) = xml[start..].find('>') {
            return xml[start..start + end + 1].to_string();
        }
    }
    String::new()
}

/// Find a balanced element (`<prefix:local ...> ... </prefix:local>`) starting
/// at or after `from`; returns byte ranges (start, end).
pub fn find_element(xml: &str, from: usize, prefix: &str, local: &str) -> Option<(usize, usize)> {
    let open_needle = format!("<{prefix}:{local}");
    let close_needle = format!("</{prefix}:{local}>");
    let mut search_from = from;
    let start = loop {
        let candidate = xml[search_from..].find(&open_needle)? + search_from;
        let after = xml.as_bytes().get(candidate + open_needle.len()).copied().unwrap_or(b' ');
        if after == b'>' || after == b' ' || after == b'/' || after == b'\t' || after == b'\n' || after == b'\r' {
            break candidate;
        }
        search_from = candidate + open_needle.len();
    };
    let open_end = xml[start..].find('>')? + start;
    if xml[start..=open_end].ends_with("/>") {
        return Some((start, open_end + 1));
    }
    let mut depth = 1usize;
    let mut cursor = open_end + 1;
    loop {
        let next_open = xml[cursor..].find(&open_needle).map(|offset| cursor + offset);
        let next_close = xml[cursor..].find(&close_needle).map(|offset| cursor + offset);
        match (next_open, next_close) {
            (Some(open_pos), Some(close_pos)) if open_pos < close_pos => {
                // Ignore nested tags that are really the prefix of a longer name.
                let after = xml.as_bytes().get(open_pos + open_needle.len()).copied().unwrap_or(b' ');
                if after == b'>' || after == b' ' || after == b'/' {
                    depth += 1;
                }
                cursor = open_pos + open_needle.len();
            }
            (_, Some(close_pos)) => {
                depth -= 1;
                cursor = close_pos + close_needle.len();
                if depth == 0 {
                    return Some((start, cursor));
                }
            }
            (None, None) => return None,
            _ => return None,
        }
    }
}

fn emu(pt: f64) -> i64 {
    (pt * EMU_PER_PT).round() as i64
}

pub fn docx_anchor_run(equation: &ExportEquation, rel_id: &str, docpr_id: u32) -> String {
    let built = &equation.built;
    let cx = emu(built.metrics.width_pt);
    let cy = emu(built.metrics.height_pt);
    let name = format!("Formularly Equation {}", built.id);
    let descr = format!("Formularly equation {}", built.id);
    format!(
        "<w:r><w:drawing><wp:inline distT=\"0\" distB=\"0\" distL=\"0\" distR=\"0\"><wp:extent cx=\"{cx}\" cy=\"{cy}\"/><wp:effectExtent l=\"0\" t=\"0\" r=\"0\" b=\"0\"/><wp:docPr id=\"{docpr_id}\" name=\"{name}\" descr=\"{descr}\"/><wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a=\"http://schemas.openxmlformats.org/drawingml/2006/main\" noChangeAspect=\"1\"/></wp:cNvGraphicFramePr><a:graphic xmlns:a=\"http://schemas.openxmlformats.org/drawingml/2006/main\"><a:graphicData uri=\"http://schemas.openxmlformats.org/drawingml/2006/picture\"><pic:pic xmlns:pic=\"http://schemas.openxmlformats.org/drawingml/2006/picture\"><pic:nvPicPr><pic:cNvPr id=\"{docpr_id}\" name=\"equation_{id}.png\" descr=\"{descr}\"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed=\"{rel_id}\"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x=\"0\" y=\"0\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>",
        id = built.id,
        name = xml_escape_attr(&name),
        descr = xml_escape_attr(&descr),
    )
}

/// Build a `.docx` document with own equations (or Word equations when the
/// caller supplied `word_xml`).
pub fn build_docx(
    title: &str,
    description: &str,
    equations: &[ExportEquation],
    numbered: bool,
) -> CliResult<Vec<u8>> {
    if equations.is_empty() {
        return Err(CliError::usage("at least one equation is required"));
    }
    let mut package = Package::from_bytes(BLANK_DOCX)?;
    let template_doc = package
        .get_str("word/document.xml")
        .ok_or_else(|| CliError::failure("blank document template has no word/document.xml"))?;
    let root_open = template_root_open(&template_doc, "w:document");
    let sect_pr = template_doc
        .find("<w:sectPr")
        .and_then(|start| template_doc[start..].find("</w:sectPr>").map(|end| start + end + 11))
        .map(|end| {
            let start = template_doc.find("<w:sectPr").unwrap();
            template_doc[start..end].to_string()
        })
        .unwrap_or_default();

    let mut rels = package
        .get_str("word/_rels/document.xml.rels")
        .ok_or_else(|| CliError::failure("blank document template has no relationships part"))?;
    let mut content_types = package
        .get_str("[Content_Types].xml")
        .ok_or_else(|| CliError::failure("blank document template has no content types"))?;
    ensure_default_content_type(&mut content_types, "png", "image/png");
    ensure_default_content_type(&mut content_types, "rels", "application/vnd.openxmlformats-package.relationships+xml");
    ensure_default_content_type(&mut content_types, "xml", "application/xml");
    ensure_override_content_type(&mut content_types, "word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml");

    // Make sure the document is related to the customXml store.
    let store_part = "customXml/item1.xml";
    if !rels.contains(&format!("Target=\"../{store_part}\"")) {
        add_relationship(&mut rels, RT_CUSTOM_XML, &format!("../{store_part}"));
    }

    let mut body = String::new();
    if !title.is_empty() {
        body.push_str(&format!(
            "<w:p><w:pPr><w:pStyle w:val=\"Title\"/></w:pPr><w:r><w:t xml:space=\"preserve\">{}</w:t></w:r></w:p>",
            xml_escape_text(title)
        ));
    }
    if !description.is_empty() {
        body.push_str(&format!(
            "<w:p><w:r><w:t xml:space=\"preserve\">{}</w:t></w:r></w:p>",
            xml_escape_text(description)
        ));
    }

    let mut payloads = Vec::new();
    let mut docpr = 10u32;
    for (index, equation) in equations.iter().enumerate() {
        let built = &equation.built;
        if let Some(word_xml) = &equation.word_xml {
            body.push_str("<w:p><w:pPr><w:jc w:val=\"center\"/></w:pPr>");
            body.push_str(word_xml);
            body.push_str("</w:p>");
            continue;
        }
        payloads.push(built.payload.clone());
        let media_name = format!("word/media/equation_{}.png", built.id);
        package.set(&media_name, built.png.clone());
        let rel_id = add_relationship(&mut rels, RT_IMAGE, &format!("media/equation_{}.png", built.id));
        docpr += 1;
        let run = docx_anchor_run(equation, &rel_id, docpr);
        let is_numbered = numbered || built.payload.get("numbering").is_some();
        if is_numbered {
            let number = index + 1;
            let core = built.id.trim_start_matches("eq_");
            body.push_str(&format!(
                "<w:p><w:pPr><w:jc w:val=\"center\"/></w:pPr><w:bookmarkStart w:id=\"{}\" w:name=\"feqnum_{}\"/>{run}<w:bookmarkEnd w:id=\"{}\"/><w:r><w:tab/><w:t>({number})</w:t></w:r></w:p>",
                100 + index,
                core,
                100 + index
            ));
        } else {
            body.push_str(&format!(
                "<w:p><w:pPr><w:jc w:val=\"center\"/></w:pPr>{run}</w:p>"
            ));
        }
    }

    let document = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n{root_open}<w:body>{body}{sect_pr}</w:body></w:document>"
    );
    package.set_str("word/document.xml", &document);
    package.set_str("word/_rels/document.xml.rels", &rels);
    package.set_str("[Content_Types].xml", &content_types);
    package.set_str(store_part, &store_xml(&payloads));
    package.set_str("customXml/itemProps1.xml", &item_props_xml());
    package.set_str("customXml/_rels/item1.xml.rels", &item_rels_xml());
    ensure_override_content_type(
        &mut content_types,
        "customXml/itemProps1.xml",
        CT_CUSTOM_XML_PROPS,
    );
    package.set_str("[Content_Types].xml", &content_types);
    package.to_bytes()
}

pub fn pptx_picture_shape(equation: &ExportEquation, rel_id: &str, shape_id: u32, x: i64, y: i64, cx: i64, cy: i64) -> String {
    let built = &equation.built;
    let descr = format!("Formularly equation {}", built.id);
    format!(
        "<p:pic><p:nvPicPr><p:cNvPr id=\"{shape_id}\" name=\"Formularly Equation {id}\" descr=\"{descr}\"/><p:cNvPicPr><a:picLocks noChangeAspect=\"1\"/></p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed=\"{rel_id}\"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x=\"{x}\" y=\"{y}\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr></p:pic>",
        id = built.id,
        descr = xml_escape_attr(&descr),
    )
}

/// Build a `.pptx` presentation with own equations on the first slide.
pub fn build_pptx(
    title: &str,
    description: &str,
    equations: &[ExportEquation],
    numbered: bool,
) -> CliResult<Vec<u8>> {
    if equations.is_empty() {
        return Err(CliError::usage("at least one equation is required"));
    }
    let mut package = Package::from_bytes(BLANK_PPTX)?;
    let mut presentation = package
        .get_str("ppt/presentation.xml")
        .ok_or_else(|| CliError::failure("blank presentation template has no presentation part"))?;
    let mut presentation_rels = package
        .get_str("ppt/_rels/presentation.xml.rels")
        .ok_or_else(|| CliError::failure("blank presentation template has no presentation relationships"))?;
    let mut content_types = package
        .get_str("[Content_Types].xml")
        .ok_or_else(|| CliError::failure("blank presentation template has no content types"))?;
    ensure_default_content_type(&mut content_types, "png", "image/png");
    ensure_override_content_type(&mut content_types, "customXml/itemProps1.xml", CT_CUSTOM_XML_PROPS);
    ensure_override_content_type(&mut content_types, "ppt/slides/slide1.xml", "application/vnd.openxmlformats-officedocument.presentationml.slide+xml");

    let store_part = "customXml/item1.xml";
    let store_rel = if presentation_rels.contains(&format!("Target=\"../{store_part}\"")) {
        // Reuse the existing relationship id when the template already has one.
        presentation_rels
            .split("<Relationship ")
            .find(|chunk| chunk.contains(&format!("Target=\"../{store_part}\"")))
            .and_then(|chunk| xml_attr(chunk, "Id"))
            .unwrap_or_else(|| "rId8".to_string())
    } else {
        add_relationship(&mut presentation_rels, RT_CUSTOM_XML, &format!("../{store_part}"))
    };
    if !presentation.contains("<p:custDataLst") {
        let cust = format!("<p:custDataLst><p:custData r:id=\"{store_rel}\"/></p:custDataLst>");
        if let Some(pos) = presentation.find("<p:defaultTextStyle") {
            presentation.insert_str(pos, &cust);
        } else if let Some(pos) = presentation.rfind("</p:presentation>") {
            presentation.insert_str(pos, &cust);
        }
    }

    let mut slide = String::from(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<p:sld xmlns:a=\"http://schemas.openxmlformats.org/drawingml/2006/main\" xmlns:p=\"http://schemas.openxmlformats.org/presentationml/2006/main\" xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\" xmlns:a14=\"http://schemas.microsoft.com/office/drawing/2010/main\" xmlns:m=\"http://schemas.openxmlformats.org/officeDocument/2006/math\"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id=\"1\" name=\"\"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>",
    );
    let mut shape_id = 2u32;
    if !title.is_empty() || !description.is_empty() {
        let heading = if title.is_empty() { description } else { title };
        slide.push_str(&format!(
            "<p:sp><p:nvSpPr><p:cNvPr id=\"{shape_id}\" name=\"Title\"/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x=\"457200\" y=\"274638\"/><a:ext cx=\"8229600\" cy=\"914400\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang=\"en-US\" sz=\"3200\" dirty=\"0\"/><a:t>{}</a:t></a:r></a:p></p:txBody></p:sp>",
            xml_escape_text(heading)
        ));
        shape_id += 1;
    }
    if !description.is_empty() && !title.is_empty() {
        slide.push_str(&format!(
            "<p:sp><p:nvSpPr><p:cNvPr id=\"{shape_id}\" name=\"Description\"/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x=\"457200\" y=\"1188720\"/><a:ext cx=\"8229600\" cy=\"457200\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang=\"en-US\" sz=\"1600\" dirty=\"0\"/><a:t>{}</a:t></a:r></a:p></p:txBody></p:sp>",
            xml_escape_text(description)
        ));
        shape_id += 1;
    }

    let mut slide_rels = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout\" Target=\"../slideLayouts/slideLayout7.xml\"/></Relationships>".to_string();
    let slide_width_emu = 9144000i64;
    let content_left = 457200i64;
    let content_width = slide_width_emu - 2 * content_left;
    let mut y_cursor = 1_700_000i64;
    let mut payloads = Vec::new();
    let mut number_counter = 0usize;
    for equation in equations {
        let built = &equation.built;
        let mut cx = emu(built.metrics.width_pt);
        let mut cy = emu(built.metrics.height_pt);
        if cx > content_width && cx > 0 {
            let scale = content_width as f64 / cx as f64;
            cx = (cx as f64 * scale).round() as i64;
            cy = (cy as f64 * scale).round() as i64;
        }
        let x = (slide_width_emu - cx) / 2;
        if y_cursor + cy > 6_400_000 {
            y_cursor = 1_700_000;
        }
        if let Some(word_xml) = &equation.word_xml {
            payloads.push(built.payload.clone());
            let is_numbered = numbered
                || built.payload.get("numbering").map(|v| !v.is_null()).unwrap_or(false);
            let number_run = if is_numbered {
                number_counter += 1;
                format!(
                    "<a:r><a:rPr lang=\"en-US\"/><a:t xml:space=\"preserve\">  ({number_counter})</a:t></a:r>"
                )
            } else {
                String::new()
            };
            let shape = format!(
                "<p:sp><p:nvSpPr><p:cNvPr id=\"{shape_id}\" name=\"Formularly Equation {id}\"/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x=\"{x}\" y=\"{y_cursor}\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a14:m>{word_xml}</a14:m>{number_run}</a:p></p:txBody></p:sp>",
                id = built.id
            );
            slide.push_str(&shape);
        } else {
            payloads.push(built.payload.clone());
            package.set(&format!("ppt/media/equation_{}.png", built.id), built.png.clone());
            let rel_id = add_relationship(&mut slide_rels, RT_IMAGE, &format!("../media/equation_{}.png", built.id));
            slide.push_str(&pptx_picture_shape(equation, &rel_id, shape_id, x, y_cursor, cx, cy));
        }
        y_cursor += cy + 228600;
        shape_id += 1;
    }
    slide.push_str("</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>");
    package.set_str("ppt/slides/slide1.xml", &slide);
    package.set_str("ppt/slides/_rels/slide1.xml.rels", &slide_rels);
    package.set_str("ppt/presentation.xml", &presentation);
    package.set_str("ppt/_rels/presentation.xml.rels", &presentation_rels);
    package.set_str(store_part, &store_xml(&payloads));
    package.set_str("customXml/itemProps1.xml", &item_props_xml());
    package.set_str("customXml/_rels/item1.xml.rels", &item_rels_xml());
    package.set_str("[Content_Types].xml", &content_types);
    package.to_bytes()
}

/// Build an OpenDocument text file (`.odt`) with own equations.
pub fn build_odt(title: &str, description: &str, equations: &[ExportEquation]) -> CliResult<Vec<u8>> {
    if equations.is_empty() {
        return Err(CliError::usage("at least one equation is required"));
    }
    let mut package = Package::default();
    package.set("mimetype", b"application/vnd.oasis.opendocument.text".to_vec());
    let mut manifest = String::from(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<manifest:manifest xmlns:manifest=\"urn:oasis:names:tc:opendocument:xmlns:manifest:1.0\" manifest:version=\"1.2\"><manifest:file-entry manifest:full-path=\"/\" manifest:version=\"1.2\" manifest:media-type=\"application/vnd.oasis.opendocument.text\"/><manifest:file-entry manifest:full-path=\"content.xml\" manifest:media-type=\"text/xml\"/><manifest:file-entry manifest:full-path=\"styles.xml\" manifest:media-type=\"text/xml\"/><manifest:file-entry manifest:full-path=\"meta.xml\" manifest:media-type=\"text/xml\"/>",
    );
    let mut content = String::from(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<office:document-content xmlns:office=\"urn:oasis:names:tc:opendocument:xmlns:office:1.0\" xmlns:text=\"urn:oasis:names:tc:opendocument:xmlns:text:1.0\" xmlns:draw=\"urn:oasis:names:tc:opendocument:xmlns:drawing:1.0\" xmlns:svg=\"urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0\" xmlns:xlink=\"http://www.w3.org/1999/xlink\" office:version=\"1.2\"><office:body><office:text>",
    );
    if !title.is_empty() {
        content.push_str(&format!(
            "<text:h text:outline-level=\"1\">{}</text:h>",
            xml_escape_text(title)
        ));
    }
    if !description.is_empty() {
        content.push_str(&format!(
            "<text:p text:style-name=\"Standard\">{}</text:p>",
            xml_escape_text(description)
        ));
    }
    let mut meta = String::from(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<office:document-meta xmlns:office=\"urn:oasis:names:tc:opendocument:xmlns:office:1.0\" xmlns:meta=\"urn:oasis:names:tc:opendocument:xmlns:meta:1.0\" xmlns:dc=\"http://purl.org/dc/elements/1.1/\" office:version=\"1.2\"><office:meta>",
    );
    if !title.is_empty() {
        meta.push_str(&format!("<dc:title>{}</dc:title>", xml_escape_text(title)));
    }
    meta.push_str(&format!(
        "<meta:generator>Formularly {}</meta:generator>",
        formularly_core::PRODUCT_VERSION
    ));
    for equation in equations {
        let built = &equation.built;
        let media = format!("Pictures/equation_{}.png", built.id);
        package.set(&media, built.png.clone());
        manifest.push_str(&format!(
            "<manifest:file-entry manifest:full-path=\"{media}\" manifest:media-type=\"image/png\"/>"
        ));
        // ODF falls back to a full-page paragraph when no image size is set;
        // give the frame its exact point size so it stays sharp in print.
        content.push_str(&format!(
            "<text:p text:style-name=\"Standard\"><draw:frame draw:name=\"Formularly Equation {id}\" text:anchor-type=\"as-char\" svg:width=\"{w}pt\" svg:height=\"{h}pt\" draw:z-index=\"0\"><draw:image xlink:href=\"{media}\" xlink:type=\"simple\" xlink:show=\"embed\" xlink:actuate=\"onLoad\"/><svg:title>{id}</svg:title><svg:desc>Formularly equation {id}</svg:desc></draw:frame></text:p>",
            id = built.id,
            w = built.metrics.width_pt,
            h = built.metrics.height_pt,
        ));
        meta.push_str(&format!(
            "<meta:user-defined meta:name=\"formularly.equation.{id}\">{}</meta:user-defined>",
            xml_escape_text(&built.payload_json),
            id = built.id
        ));
    }
    content.push_str("</office:text></office:body></office:document-content>");
    meta.push_str("</office:meta></office:document-meta>");
    manifest.push_str("</manifest:manifest>");
    let styles = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<office:document-styles xmlns:office=\"urn:oasis:names:tc:opendocument:xmlns:office:1.0\" xmlns:style=\"urn:oasis:names:tc:opendocument:xmlns:style:1.0\" xmlns:text=\"urn:oasis:names:tc:opendocument:xmlns:text:1.0\" xmlns:fo=\"urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0\" office:version=\"1.2\"><office:styles><style:style style:name=\"Standard\" style:family=\"paragraph\"><style:paragraph-properties fo:text-align=\"center\"/></style:style></office:styles></office:document-styles>";
    package.set_str("META-INF/manifest.xml", &manifest);
    package.set_str("content.xml", &content);
    package.set_str("styles.xml", styles);
    package.set_str("meta.xml", &meta);
    package.to_bytes()
}


/// Count Word equation elements (one per equation, whether inline or display).
pub fn count_omml(xml: &str) -> usize {
    xml.matches("<m:oMath>").count() + xml.matches("<m:oMath ").count()
        + xml.matches("<m:oMath/>").count()
}

/// Validate a Formularly document package and report its equations.
pub fn validate_package(bytes: &[u8], format: &str) -> CliResult<Value> {
    let package = Package::from_bytes(bytes)?;
    let mut errors: Vec<String> = Vec::new();
    let mut own: Vec<Value> = Vec::new();
    let mut omml_count = 0usize;
    let mut media: Vec<String> = Vec::new();
    let format = if format.is_empty() {
        detect_format(&package)
    } else {
        format.to_string()
    };

    match format.as_str() {
        "docx" => {
            let document = package.get_str("word/document.xml").unwrap_or_default();
            if document.is_empty() {
                errors.push("word/document.xml is missing".to_string());
            } else if !document.contains("</w:document>") {
                errors.push("word/document.xml is not closed".to_string());
            }
            if !package.contains("[Content_Types].xml") {
                errors.push("[Content_Types].xml is missing".to_string());
            }
            if !package.contains("word/settings.xml") {
                errors.push("word/settings.xml is missing".to_string());
            } else if let Some(settings) = package.get_str("word/settings.xml") {
                if !settings.contains("compatibilityMode") {
                    errors.push("settings.xml does not set compatibility mode".to_string());
                }
            }
            omml_count = count_omml(&document);
            let rels = package.get_str("word/_rels/document.xml.rels").unwrap_or_default();
            for name in package.names() {
                if name.starts_with("word/media/") {
                    media.push(name.clone());
                }
            }
            let payloads = read_store(&package);
            for payload in &payloads {
                check_payload(payload, &mut errors);
                own.push(payload_summary(payload));
            }
            // Every own picture anchor must name a stored equation and have a
            // relationship to an existing image.
            let mut cursor = 0usize;
            while let Some((start, end)) = find_element(&document, cursor, "wp", "inline") {
                let block = &document[start..end];
                if block.contains("Formularly Equation ") || block.contains("Formularly equation ") {
                    let docpr = find_tag(&block, "wp:docPr").unwrap_or_default();
                    let name = xml_attr(&docpr, "name").unwrap_or_default();
                    let descr = xml_attr(&docpr, "descr").unwrap_or_default();
                    let id = descr
                        .split_whitespace()
                        .last()
                        .unwrap_or("")
                        .to_string();
                    if id.is_empty() || !name.contains(&id) {
                        errors.push(format!("own anchor has no equation id: {name}"));
                    } else if !payloads.iter().any(|payload| payload.get("id").and_then(Value::as_str) == Some(id.as_str())) {
                        errors.push(format!("own anchor {id} has no stored payload"));
                    }
                    if let Some(blip) = find_tag(&block, "a:blip") {
                        if let Some(embed) = xml_attr(&blip, "r:embed") {
                            if !rels.contains(&format!("Id=\"{embed}\"")) {
                                errors.push(format!("picture anchor references missing relationship {embed}"));
                            }
                        }
                    }
                }
                cursor = end;
            }
        }
        "pptx" => {
            let presentation = package.get_str("ppt/presentation.xml").unwrap_or_default();
            if presentation.is_empty() {
                errors.push("ppt/presentation.xml is missing".to_string());
            }
            let mut slide_names: Vec<String> = package
                .names()
                .into_iter()
                .filter(|name| name.starts_with("ppt/slides/slide") && name.ends_with(".xml") && !name.contains("_rels"))
                .collect();
            slide_names.sort();
            if slide_names.is_empty() {
                errors.push("presentation has no slides".to_string());
            }
            for slide_name in &slide_names {
                let slide = package.get_str(slide_name).unwrap_or_default();
                omml_count += count_omml(&slide);
            }
            for name in package.names() {
                if name.starts_with("ppt/media/") {
                    media.push(name.clone());
                }
            }
            let payloads = read_store(&package);
            for payload in &payloads {
                check_payload(payload, &mut errors);
                own.push(payload_summary(payload));
            }
            if !payloads.is_empty() && !presentation.contains("custData") {
                errors.push("presentation.xml has no custom data reference for the equation store".to_string());
            }
        }
        "odt" => {
            let mimetype = package.get("mimetype").map(|data| String::from_utf8_lossy(data).to_string()).unwrap_or_default();
            if mimetype != "application/vnd.oasis.opendocument.text" {
                errors.push(format!("odt mimetype is wrong: {mimetype:?}"));
            }
            let content = package.get_str("content.xml").unwrap_or_default();
            if content.is_empty() {
                errors.push("content.xml is missing".to_string());
            }
            if !package.contains("META-INF/manifest.xml") {
                errors.push("META-INF/manifest.xml is missing".to_string());
            }
            let meta = package.get_str("meta.xml").unwrap_or_default();
            let mut cursor = 0usize;
            while let Some(found) = meta[cursor..].find("<meta:user-defined") {
                let start = cursor + found;
                let Some(open_end) = meta[start..].find('>').map(|offset| start + offset + 1) else { break };
                let Some(close_rel) = meta[open_end..].find("</meta:user-defined>") else { break };
                let text = xml_text_content(&meta[open_end..open_end + close_rel]);
                cursor = open_end + close_rel + 20;
                if let Ok(payload) = serde_json::from_str::<Value>(&text) {
                    check_payload(&payload, &mut errors);
                    own.push(payload_summary(&payload));
                } else {
                    errors.push("meta.xml holds an unreadable equation payload".to_string());
                }
            }
            for name in package.names() {
                if name.starts_with("Pictures/") {
                    media.push(name);
                }
            }
        }
        other => {
            errors.push(format!("unsupported document format: {other}"));
        }
    }

    set_store_summary(&package, &mut own, &mut errors);
    // Documents written by the native writers keep the payload in each OLE
    // object rather than only in the customXml store; include those objects.
    if format == "docx" || format == "pptx" {
        if let Ok(report) = formularly_ooxml::scan::scan_package(bytes) {
            for item in &report.own {
                if let Some(payload) = &item.payload {
                    let id = payload.get("id").and_then(Value::as_str).unwrap_or("");
                    let already = own.iter().any(|entry| entry.get("id").and_then(Value::as_str) == Some(id));
                    if !already && !id.is_empty() {
                        check_payload(payload, &mut errors);
                        own.push(payload_summary(payload));
                    }
                }
                for issue in &item.payload_issues {
                    errors.push(issue.clone());
                }
            }
        }
    }

    Ok(json!({
        "ok": errors.is_empty(),
        "format": format,
        "equations": own.len(),
        "own_equations": own,
        "omml_count": omml_count,
        "media": media,
        "errors": errors,
        "bytes": bytes.len(),
    }))
}

fn set_store_summary(package: &Package, own: &mut Vec<Value>, errors: &mut Vec<String>) {
    let _ = (package, own, errors);
}

fn payload_summary(payload: &Value) -> Value {
    let report = formularly_core::model::validate_payload(payload, false, None);
    json!({
        "id": payload.get("id").cloned().unwrap_or(Value::Null),
        "kind": payload.get("kind").cloned().unwrap_or_else(|| json!("display")),
        "rev": payload.get("rev").cloned().unwrap_or_else(|| json!(1)),
        "latex": payload.get("latex").cloned().unwrap_or(Value::Null),
        "source": payload.get("source").cloned().unwrap_or(Value::Null),
        "anchor": "picture",
        "has_ast": payload.get("ast").map(|ast| ast.is_object() && ast.get("children").is_some()).unwrap_or(false),
        "render": payload.get("render").cloned().unwrap_or(Value::Null),
        "payload_valid": report.ok(),
    })
}

/// Check the fields and hashes of an own equation payload.
pub fn check_payload(payload: &Value, errors: &mut Vec<String>) {
    let report = formularly_core::model::validate_payload(payload, false, None);
    for issue in report.errors {
        errors.push(format!("{}: {}", issue.code, issue.message));
    }
}

fn find_tag(xml: &str, tag: &str) -> Option<String> {
    let start = xml.find(&format!("<{tag}"))?;
    let end = xml[start..].find('>')? + start + 1;
    Some(xml[start..end].to_string())
}

/// Detect the package format from its parts.
pub fn detect_format(package: &Package) -> String {
    if package.contains("word/document.xml") {
        "docx".to_string()
    } else if package.contains("ppt/presentation.xml") {
        "pptx".to_string()
    } else if package.contains("mimetype") && package.contains("content.xml") {
        "odt".to_string()
    } else {
        "unknown".to_string()
    }
}

/// Read a package from disk, returning a clear error for non-zip input.
pub fn read_package_file(path: &str) -> CliResult<(Package, String)> {
    let bytes = std::fs::read(path)
        .map_err(|error| CliError::failure(format!("cannot read {path}: {error}")))?;
    let package = Package::from_bytes(&bytes)?;
    let format = detect_format(&package);
    if format == "unknown" {
        return Err(CliError::usage(format!(
            "{path}: not a Word, PowerPoint or OpenDocument package"
        )));
    }
    Ok((package, format))
}

/// Build the picture payload metadata for an equation written directly to PNG.
pub fn png_with_payload(plain_png: &[u8], payload_json: &str, metrics: &crate::engine::Metrics) -> CliResult<Vec<u8>> {
    add_png_metadata(plain_png, payload_json, metrics)
}

/// Extract the embedded equation payload from a PNG image, when present.
pub fn png_embedded_payload(png: &[u8]) -> Option<Value> {
    png_payload(png)
}

/// Decorate a rendered SVG with the payload metadata.
pub fn svg_with_payload(svg: &str, payload_json: &str, id: &str, rev: u32, kind: &str) -> String {
    decorate_svg(svg, payload_json, id, rev, kind)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn attributes_and_text_content_are_decoded() {
        let tag = r#"<wp:docPr id="7" name="Formularly Equation eq_ABC" descr="Formularly equation eq_ABC"/>"#;
        assert_eq!(xml_attr(tag, "id").as_deref(), Some("7"));
        assert_eq!(xml_attr(tag, "name").as_deref(), Some("Formularly Equation eq_ABC"));
        assert_eq!(xml_attr(tag, "missing"), None);
        assert_eq!(xml_text_content("<![CDATA[{\"a\":1}]]>"), "{\"a\":1}");
        assert_eq!(xml_text_content("a &amp; b &lt;c&gt;"), "a & b <c>");
    }

    #[test]
    fn store_round_trip_preserves_payloads() {
        let payload = json!({
            "format": "formularly-equation",
            "version": 1,
            "id": "eq_TEST12345678",
            "rev": 2,
            "kind": "display",
            "source": "import",
            "created": "2026-01-01T00:00:00Z",
            "updated": "2026-01-01T00:00:00Z",
            "ast": {"version": 1, "type": "math", "style": "display", "children": []},
            "latex": "x < y & z",
            "style": {"size_pt": 12.0},
            "render": {"width_pt": 10.0, "height_pt": 5.0, "depth_pt": 1.0, "font_size_pt": 12.0, "dpi": 300},
            "hashes": {"ast": "a", "semantic": "b", "format": "c", "payload": "d"},
        });
        let xml = store_xml(&[payload.clone()]);
        assert!(xml.contains("<feq:equations"));
        assert!(xml.contains("id=\"eq_TEST12345678\""));
        assert!(xml.contains("<feq:payload>"));
        let parsed = parse_store(&xml);
        assert_eq!(parsed.len(), 1);
        assert_eq!(parsed[0]["id"], "eq_TEST12345678");
        assert_eq!(parsed[0]["latex"], "x < y & z");
        assert_eq!(parsed[0]["rev"], 2);
        assert_eq!(parsed[0]["ast"]["type"], "math");
        assert_eq!(parsed[0]["hashes"]["payload"], "d");
        // The legacy store shape is still readable.
        let legacy = "<?xml version=\"1.0\"?><meq:equations xmlns:meq=\"urn:openmath:eq:1\" version=\"1\"><meq:equation id=\"eq_LEGACY123456\" rev=\"1\" kind=\"display\" source=\"editor\"><meq:latex>x^2</meq:latex><meq:payload><![CDATA[{\"format\":\"formularly-equation/1\",\"id\":\"eq_LEGACY123456\",\"latex\":\"x^2\"}]]></meq:payload></meq:equation></meq:equations>";
        let legacy_parsed = parse_store(legacy);
        assert_eq!(legacy_parsed.len(), 1);
        assert_eq!(legacy_parsed[0]["id"], "eq_LEGACY123456");
    }

    #[test]
    fn finds_balanced_elements() {
        let xml = r#"<w:p><m:oMathPara><m:oMath><m:e>1</m:e></m:oMath></m:oMathPara><m:oMath><m:e>2</m:e></m:oMath></w:p>"#;
        let (start, end) = find_element(xml, 0, "m", "oMathPara").unwrap();
        assert!(xml[start..end].starts_with("<m:oMathPara>"));
        assert!(xml[start..end].ends_with("</m:oMathPara>"));
        let (start2, end2) = find_element(xml, end, "m", "oMath").unwrap();
        assert_eq!(&xml[start2..end2], "<m:oMath><m:e>2</m:e></m:oMath>");
        let (inline_start, inline_end) = find_element(xml, 0, "m", "oMath").unwrap();
        assert!(xml[inline_start..inline_end].starts_with("<m:oMath>"));
        assert_eq!(count_omml(xml), 2);
    }

    #[test]
    fn package_round_trip_and_content_types() {
        let mut package = Package::default();
        package.set_str("a.txt", "hello");
        package.set_str("b/c.xml", "<x/>");
        let bytes = package.to_bytes().unwrap();
        let opened = Package::from_bytes(&bytes).unwrap();
        assert_eq!(opened.get_str("a.txt").as_deref(), Some("hello"));
        assert_eq!(opened.names().len(), 2);
        let mut types = String::from("<Types><Default Extension=\"xml\" ContentType=\"application/xml\"/></Types>");
        ensure_default_content_type(&mut types, "png", "image/png");
        ensure_override_content_type(&mut types, "word/document.xml", "doc/main+xml");
        assert!(types.contains("Extension=\"png\""));
        assert!(types.contains("PartName=\"/word/document.xml\""));
        let mut rels = String::from("<Relationships><Relationship Id=\"rId1\" Type=\"t\" Target=\"x\"/></Relationships>");
        let id = add_relationship(&mut rels, "image", "media/a.png");
        assert_eq!(id, "rId2");
        assert!(rels.contains("Id=\"rId2\""));
        // Content-type helpers are idempotent.
        let before = types.clone();
        ensure_default_content_type(&mut types, "png", "image/png");
        ensure_override_content_type(&mut types, "word/document.xml", "doc/main+xml");
        assert_eq!(types, before);
    }

    #[test]
    fn xml_escaping_is_symmetric() {
        assert_eq!(xml_escape_attr("a\"b<c>&"), "a&quot;b&lt;c&gt;&amp;");
        assert_eq!(xml_escape_text("a<b>&c"), "a&lt;b&gt;&amp;c");
    }
}
