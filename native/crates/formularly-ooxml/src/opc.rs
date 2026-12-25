//! Open Packaging Conventions container: zip parts, content types and
//! relationships.
//!
//! Every generated package is written from an in-memory map of parts so the
//! writer can decide all names, content types and relationships before a
//! single byte is compressed.  Entry order and timestamps are fixed, which
//! makes the output byte-for-byte reproducible.

use std::collections::BTreeMap;
use std::io::{Cursor, Read, Write};

use crate::xml;

/// Content type of a relationships part.
pub const CT_RELS: &str = "application/vnd.openxmlformats-package.relationships+xml";
/// Content type of a plain XML part.
pub const CT_XML: &str = "application/xml";
/// Content type of an equation picture (PNG).
pub const CT_PNG: &str = "image/png";
/// Content type of an equation picture (SVG).
pub const CT_SVG: &str = "image/svg+xml";
/// Content type of an equation picture (EMF).
pub const CT_EMF: &str = "image/x-emf";
/// Content type of an equation picture (WMF).
pub const CT_WMF: &str = "image/x-wmf";
/// Content type of an embedded OLE object part.
pub const CT_OLE_OBJECT: &str = "application/vnd.openxmlformats-officedocument.oleObject";
/// Content type of custom XML item properties.
pub const CT_CUSTOM_XML_PROPS: &str =
    "application/vnd.openxmlformats-officedocument.customXmlProperties+xml";
/// Content type of the Word main document part.
pub const CT_DOCX_MAIN: &str =
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml";
/// Content type of the Word settings part.
pub const CT_SETTINGS: &str =
    "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml";
/// Content type of the Word styles part.
pub const CT_STYLES: &str =
    "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml";

/// Relationship type: main document.
pub const RT_OFFICE_DOCUMENT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument";
/// Relationship type: picture.
pub const RT_IMAGE: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image";
/// Relationship type: embedded OLE object.
pub const RT_OLE_OBJECT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject";
/// Relationship type: custom XML store.
pub const RT_CUSTOM_XML: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml";
/// Relationship type: custom XML item properties.
pub const RT_CUSTOM_XML_PROPS: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps";
/// Relationship type: settings part.
pub const RT_SETTINGS: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings";

/// Errors from reading or writing a package.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OpcError(pub String);

impl std::fmt::Display for OpcError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for OpcError {}

impl From<String> for OpcError {
    fn from(value: String) -> Self {
        OpcError(value)
    }
}

/// An in-memory OPC package.
#[derive(Debug, Clone, Default)]
pub struct Package {
    entries: BTreeMap<String, Vec<u8>>,
    order: Vec<String>,
}

impl Package {
    /// An empty package.
    pub fn new() -> Self {
        Package::default()
    }

    /// Read a package from zip bytes.
    pub fn from_bytes(bytes: &[u8]) -> Result<Self, OpcError> {
        let reader = Cursor::new(bytes);
        let mut archive =
            zip::ZipArchive::new(reader).map_err(|e| OpcError(format!("cannot open package: {e}")))?;
        let mut package = Package::new();
        for i in 0..archive.len() {
            let mut file = archive
                .by_index(i)
                .map_err(|e| OpcError(format!("cannot read package entry {i}: {e}")))?;
            if file.is_dir() {
                continue;
            }
            let name = file.name().to_string();
            if name.starts_with('/') || name.contains("..") || name.contains('\\') {
                return Err(OpcError(format!("unsafe package entry name {name:?}")));
            }
            let mut data = Vec::new();
            file.read_to_end(&mut data)
                .map_err(|e| OpcError(format!("cannot read {name}: {e}")))?;
            if package.entries.contains_key(&name) {
                return Err(OpcError(format!("duplicate package entry {name:?}")));
            }
            package.order.push(name.clone());
            package.entries.insert(name, data);
        }
        Ok(package)
    }

    /// Part names in package order.
    pub fn names(&self) -> &[String] {
        &self.order
    }

    /// Whether a part exists.
    pub fn has(&self, name: &str) -> bool {
        self.entries.contains_key(name)
    }

    /// Raw bytes of a part.
    pub fn get(&self, name: &str) -> Option<&[u8]> {
        self.entries.get(name).map(|v| v.as_slice())
    }

    /// UTF-8 text of a part.
    pub fn get_str(&self, name: &str) -> Option<&str> {
        self.entries.get(name).and_then(|v| std::str::from_utf8(v).ok())
    }

    /// Insert or replace a part, appending new names to the package order.
    pub fn set(&mut self, name: &str, data: impl Into<Vec<u8>>) {
        if !self.entries.contains_key(name) {
            self.order.push(name.to_string());
        }
        self.entries.insert(name.to_string(), data.into());
    }

    /// Remove a part.
    pub fn remove(&mut self, name: &str) -> Option<Vec<u8>> {
        self.order.retain(|n| n != name);
        self.entries.remove(name)
    }

    /// Serialise the package to deterministic zip bytes.
    pub fn to_bytes(&self) -> Result<Vec<u8>, OpcError> {
        let mut cursor = Cursor::new(Vec::new());
        {
            let mut writer = zip::ZipWriter::new(&mut cursor);
            let options = zip::write::SimpleFileOptions::default()
                .compression_method(zip::CompressionMethod::Deflated)
                .last_modified_time(zip::DateTime::default())
                .unix_permissions(0o644);
            for name in &self.order {
                let Some(data) = self.entries.get(name) else {
                    continue;
                };
                writer
                    .start_file(name.as_str(), options)
                    .map_err(|e| OpcError(format!("cannot start {name}: {e}")))?;
                writer
                    .write_all(data)
                    .map_err(|e| OpcError(format!("cannot write {name}: {e}")))?;
            }
            writer
                .finish()
                .map_err(|e| OpcError(format!("cannot finish package: {e}")))?;
        }
        Ok(cursor.into_inner())
    }

    // -- content types -----------------------------------------------------

    /// The `[Content_Types].xml` text, if present.
    pub fn content_types(&self) -> Option<&str> {
        self.get_str("[Content_Types].xml")
    }

    /// Ensure a `Default` content type mapping for `ext`.
    pub fn ensure_default(&mut self, ext: &str, content_type: &str) {
        let mut text = self
            .content_types()
            .map(|s| s.to_string())
            .unwrap_or_else(empty_content_types);
        ensure_default(&mut text, ext, content_type);
        self.set("[Content_Types].xml", text.into_bytes());
    }

    /// Ensure an `Override` content type for `/part`.
    pub fn ensure_override(&mut self, part: &str, content_type: &str) {
        let mut text = self
            .content_types()
            .map(|s| s.to_string())
            .unwrap_or_else(empty_content_types);
        ensure_override(&mut text, part, content_type);
        self.set("[Content_Types].xml", text.into_bytes());
    }

    /// Content type of a part according to the package's content types.
    pub fn content_type_of(&self, part: &str) -> Option<String> {
        self.content_types().and_then(|ct| content_type_of(ct, part))
    }

    // -- relationships -----------------------------------------------------

    /// Read the relationships of `source` ("" for the package root).
    pub fn relationships(&self, source: &str) -> Result<Relationships, OpcError> {
        let name = rels_part_name(source);
        match self.get_str(&name) {
            Some(text) => Ok(Relationships::parse(text)),
            None => Ok(Relationships::default()),
        }
    }

    /// Write the relationships of `source` back to its `.rels` part.
    pub fn set_relationships(&mut self, source: &str, rels: &Relationships) {
        let name = rels_part_name(source);
        self.set(&name, rels.to_xml().into_bytes());
    }
}

/// The default `[Content_Types].xml` document.
pub fn empty_content_types() -> String {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Types xmlns=\"{}\"><Default Extension=\"rels\" ContentType=\"{}\"/><Default Extension=\"xml\" ContentType=\"{}\"/></Types>",
        xml::CT_NS, CT_RELS, CT_XML
    )
}

/// Ensure a `Default` entry exists for `ext` (without a leading dot).
pub fn ensure_default(ct_xml: &mut String, ext: &str, content_type: &str) {
    let ext = ext.trim_start_matches('.').to_ascii_lowercase();
    for tag in xml::find_tags(ct_xml, "Default") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if let Some(have) = xml::attr_local(&attrs, "Extension") {
            if have.trim_start_matches('.').eq_ignore_ascii_case(&ext) {
                return;
            }
        }
    }
    insert_before_close(
        ct_xml,
        "</Types>",
        &format!(
            "<Default Extension=\"{}\" ContentType=\"{}\"/>",
            xml::escape_attr(&ext),
            xml::escape_attr(content_type)
        ),
    );
}

/// Ensure an `Override` entry exists for `/part`.
pub fn ensure_override(ct_xml: &mut String, part: &str, content_type: &str) {
    let part_name = format!("/{}", part.trim_start_matches('/'));
    for tag in xml::find_tags(ct_xml, "Override") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if xml::attr_local(&attrs, "PartName") == Some(part_name.as_str()) {
            // Replace the ContentType attribute value in place.
            if let Some(start) = ct_xml.find(&part_name) {
                let tail = &ct_xml[start..];
                if let Some(ct_pos) = tail.find("ContentType=") {
                    let abs = start + ct_pos;
                    let quote = ct_xml[abs + "ContentType=".len()..].chars().next();
                    if let Some(q) = quote {
                        let value_start = abs + "ContentType=".len() + q.len_utf8();
                        if let Some(value_end_rel) = ct_xml[value_start..].find(q) {
                            let value_end = value_start + value_end_rel;
                            ct_xml.replace_range(value_start..value_end, &xml::escape_attr(content_type));
                            return;
                        }
                    }
                }
            }
            return;
        }
    }
    insert_before_close(
        ct_xml,
        "</Types>",
        &format!(
            "<Override PartName=\"{}\" ContentType=\"{}\"/>",
            xml::escape_attr(&part_name),
            xml::escape_attr(content_type)
        ),
    );
}

fn insert_before_close(text: &mut String, close: &str, fragment: &str) {
    if let Some(pos) = text.rfind(close) {
        text.insert_str(pos, fragment);
    } else {
        text.push_str(fragment);
    }
}

/// Resolve the content type of a part from `[Content_Types].xml` text.
pub fn content_type_of(ct_xml: &str, part: &str) -> Option<String> {
    let part_name = format!("/{}", part.trim_start_matches('/'));
    let mut default_ext: Option<String> = None;
    for tag in xml::find_tags(ct_xml, "Default") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if xml::attr_local(&attrs, "Extension")
            .map(|e| e.trim_start_matches('.').eq_ignore_ascii_case(part.rsplit('.').next().unwrap_or("")))
            .unwrap_or(false)
        {
            default_ext = xml::attr_local(&attrs, "ContentType").map(|s| s.to_string());
        }
    }
    for tag in xml::find_tags(ct_xml, "Override") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if xml::attr_local(&attrs, "PartName") == Some(part_name.as_str()) {
            return xml::attr_local(&attrs, "ContentType").map(|s| s.to_string());
        }
    }
    default_ext
}

/// Relationship part name for a source part ("" for the package root).
pub fn rels_part_name(source: &str) -> String {
    if source.is_empty() {
        return "_rels/.rels".to_string();
    }
    match source.rsplit_once('/') {
        Some((dir, base)) => format!("{dir}/_rels/{base}.rels"),
        None => format!("_rels/{source}.rels"),
    }
}

/// The source part of a `.rels` part name, or `None` when the name is not a
/// relationship part.
pub fn source_of_rels(rels_name: &str) -> Option<String> {
    if rels_name == "_rels/.rels" {
        return Some(String::new());
    }
    let (dir, base) = rels_name.rsplit_once('/')?;
    let parent = dir.strip_suffix("/_rels").or_else(|| if dir == "_rels" { Some("") } else { None })?;
    let source = base.strip_suffix(".rels")?;
    if parent.is_empty() {
        Some(source.to_string())
    } else {
        Some(format!("{parent}/{source}"))
    }
}

/// Resolve a relationship target against its source part.
pub fn resolve_target(source_part: &str, target: &str) -> String {
    if let Some(stripped) = target.strip_prefix('/') {
        return stripped.trim_start_matches('/').to_string();
    }
    let base = source_part.rsplit_once('/').map(|(d, _)| d).unwrap_or("");
    let mut segments: Vec<&str> = if base.is_empty() {
        Vec::new()
    } else {
        base.split('/').collect()
    };
    for segment in target.split('/') {
        match segment {
            "" | "." => {}
            ".." => {
                segments.pop();
            }
            other => segments.push(other),
        }
    }
    segments.join("/")
}

/// Compute a relative relationship target from `source_part` to `target_part`.
pub fn relative_target(source_part: &str, target_part: &str) -> String {
    let base: Vec<&str> = source_part
        .rsplit_once('/')
        .map(|(d, _)| d.split('/').collect())
        .unwrap_or_default();
    let target: Vec<&str> = target_part.split('/').collect();
    let mut common = 0usize;
    while common < base.len() && common + 1 < target.len() && base[common] == target[common] {
        common += 1;
    }
    let mut out: Vec<&str> = Vec::new();
    for _ in common..base.len() {
        out.push("..");
    }
    out.extend_from_slice(&target[common..]);
    out.join("/")
}

/// One relationship entry.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Relationship {
    pub id: String,
    pub rel_type: String,
    pub target: String,
    pub target_mode: Option<String>,
}

/// The relationships of one source part.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Relationships {
    pub items: Vec<Relationship>,
}

impl Relationships {
    /// Parse a `.rels` document.
    pub fn parse(text: &str) -> Self {
        let mut items = Vec::new();
        for tag in xml::find_tags(text, "Relationship") {
            if tag.starts_with("</") {
                continue;
            }
            let attrs = xml::parse_attrs(tag);
            let id = xml::attr_local(&attrs, "Id").unwrap_or("").to_string();
            let rel_type = xml::attr_local(&attrs, "Type").unwrap_or("").to_string();
            let target = xml::attr_local(&attrs, "Target").unwrap_or("").to_string();
            let mode = xml::attr_local(&attrs, "TargetMode")
                .filter(|m| !m.is_empty())
                .map(|m| m.to_string());
            if !id.is_empty() {
                items.push(Relationship {
                    id,
                    rel_type,
                    target,
                    target_mode: mode,
                });
            }
        }
        Relationships { items }
    }

    /// Serialise the relationships part.
    pub fn to_xml(&self) -> String {
        let mut out = String::new();
        out.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n");
        out.push_str(&format!("<Relationships xmlns=\"{}\">", xml::PR_NS));
        for rel in &self.items {
            out.push_str(&format!(
                "<Relationship Id=\"{}\" Type=\"{}\" Target=\"{}\"",
                xml::escape_attr(&rel.id),
                xml::escape_attr(&rel.rel_type),
                xml::escape_attr(&rel.target)
            ));
            if let Some(mode) = &rel.target_mode {
                out.push_str(&format!(" TargetMode=\"{}\"", xml::escape_attr(mode)));
            }
            out.push_str("/>");
        }
        out.push_str("</Relationships>");
        out
    }

    /// The next free relationship id (`rIdN`).
    pub fn next_id(&self) -> String {
        let mut max = 0u32;
        for rel in &self.items {
            if let Some(rest) = rel.id.strip_prefix("rId") {
                if let Ok(n) = rest.parse::<u32>() {
                    max = max.max(n);
                }
            }
        }
        let mut candidate = max + 1;
        loop {
            let id = format!("rId{candidate}");
            if !self.items.iter().any(|r| r.id == id) {
                return id;
            }
            candidate += 1;
        }
    }

    /// Add a new relationship and return its id.
    pub fn add(&mut self, rel_type: &str, target: &str) -> String {
        let id = self.next_id();
        self.items.push(Relationship {
            id: id.clone(),
            rel_type: rel_type.to_string(),
            target: target.to_string(),
            target_mode: None,
        });
        id
    }

    /// Return the id of an existing relationship with the same type and
    /// target, adding one when none exists.
    pub fn ensure(&mut self, rel_type: &str, target: &str) -> String {
        if let Some(rel) = self
            .items
            .iter()
            .find(|r| r.rel_type == rel_type && r.target == target)
        {
            return rel.id.clone();
        }
        self.add(rel_type, target)
    }

    /// Find an existing relationship by type and target.
    pub fn find(&self, rel_type: &str, target: &str) -> Option<&Relationship> {
        self.items
            .iter()
            .find(|r| r.rel_type == rel_type && r.target == target)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rels_names_round_trip() {
        assert_eq!(rels_part_name(""), "_rels/.rels");
        assert_eq!(rels_part_name("word/document.xml"), "word/_rels/document.xml.rels");
        assert_eq!(source_of_rels("_rels/.rels"), Some(String::new()));
        assert_eq!(source_of_rels("word/_rels/document.xml.rels"), Some("word/document.xml".to_string()));
        assert_eq!(source_of_rels("customXml/_rels/item2.xml.rels"), Some("customXml/item2.xml".to_string()));
    }

    #[test]
    fn targets_resolve_and_relativise() {
        assert_eq!(relative_target("word/document.xml", "word/media/eqe_x.emf"), "media/eqe_x.emf");
        assert_eq!(relative_target("word/document.xml", "word/embeddings/eqe_x.bin"), "embeddings/eqe_x.bin");
        assert_eq!(relative_target("customXml/item2.xml", "customXml/itemProps2.xml"), "itemProps2.xml");
        assert_eq!(resolve_target("word/document.xml", "media/eqe_x.emf"), "word/media/eqe_x.emf");
        assert_eq!(resolve_target("word/document.xml", "../customXml/item2.xml"), "customXml/item2.xml");
    }

    #[test]
    fn content_types_add_without_duplicates() {
        let mut ct = empty_content_types();
        ensure_default(&mut ct, "emf", CT_EMF);
        ensure_default(&mut ct, "EMF", CT_EMF);
        ensure_override(&mut ct, "/word/document.xml", CT_DOCX_MAIN);
        ensure_override(&mut ct, "word/document.xml", CT_DOCX_MAIN);
        assert_eq!(ct.matches("Extension=\"emf\"").count(), 1);
        assert_eq!(ct.matches("PartName=\"/word/document.xml\"").count(), 1);
        assert_eq!(content_type_of(&ct, "word/media/eqe_x.emf").as_deref(), Some(CT_EMF));
        assert_eq!(content_type_of(&ct, "word/document.xml").as_deref(), Some(CT_DOCX_MAIN));
    }

    #[test]
    fn relationship_ids_increment() {
        let mut rels = Relationships::default();
        let a = rels.add(RT_IMAGE, "media/a.emf");
        let b = rels.add(RT_OLE_OBJECT, "embeddings/a.bin");
        assert_eq!(a, "rId1");
        assert_eq!(b, "rId2");
        assert_eq!(rels.ensure(RT_IMAGE, "media/a.emf"), "rId1");
        assert_eq!(rels.items.len(), 2);
        let parsed = Relationships::parse(&rels.to_xml());
        assert_eq!(parsed, rels);
    }

    #[test]
    fn package_round_trips_deterministically() {
        let mut pkg = Package::new();
        pkg.set("[Content_Types].xml", empty_content_types().into_bytes());
        pkg.set("word/document.xml", b"<w:document/>".to_vec());
        let bytes = pkg.to_bytes().unwrap();
        let again = pkg.to_bytes().unwrap();
        assert_eq!(bytes, again);
        let read = Package::from_bytes(&bytes).unwrap();
        assert_eq!(read.names().len(), 2);
        assert_eq!(read.get("word/document.xml"), Some(&b"<w:document/>"[..]));
    }
}
