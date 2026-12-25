//! Open Packaging Conventions storage for PowerPoint packages.
//!
//! Parts are kept in memory keyed by their package name.  Writing is
//! deterministic: entries are stored in name order with a fixed timestamp,
//! so the same deck always produces the same bytes.

use std::collections::BTreeMap;
use std::io::{Cursor, Read, Write};

use super::{escape_attr, PptxError, Result};

pub const CT_RELS: &str = "application/vnd.openxmlformats-package.relationships+xml";
pub const CT_SLIDE: &str = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml";
pub const CT_OLE_OBJECT: &str = "application/vnd.openxmlformats-officedocument.oleObject";

pub const RT_SLIDE: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide";
pub const RT_SLIDE_LAYOUT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout";
pub const RT_OLE_OBJECT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject";
pub const RT_IMAGE: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image";
pub const RT_TAGS: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags";
pub const CT_TAGS: &str =
    "application/vnd.openxmlformats-officedocument.presentationml.tags+xml";
pub const RT_CUSTOM_XML: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml";
pub const CT_CUSTOM_XML_PROPS: &str =
    "application/vnd.openxmlformats-officedocument.customXmlProperties+xml";

const NS_CONTENT_TYPES: &str = "http://schemas.openxmlformats.org/package/2006/content-types";
const NS_RELATIONSHIPS: &str = "http://schemas.openxmlformats.org/package/2006/relationships";

/// One relationship entry of a package part.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Relationship {
    pub id: String,
    pub rel_type: String,
    pub target: String,
}

/// In-memory OPC package.
#[derive(Debug, Clone)]
pub struct Package {
    entries: BTreeMap<String, Vec<u8>>,
}

fn zip_err(err: zip::result::ZipError) -> PptxError {
    PptxError::Zip(err.to_string())
}

impl Package {
    /// Read every part of a zip package.
    pub fn from_bytes(bytes: &[u8]) -> Result<Package> {
        let mut archive = zip::ZipArchive::new(Cursor::new(bytes)).map_err(zip_err)?;
        let mut entries = BTreeMap::new();
        for i in 0..archive.len() {
            let mut file = archive.by_index(i).map_err(zip_err)?;
            if file.is_dir() {
                continue;
            }
            let name = file.name().to_string();
            let mut data = Vec::with_capacity(file.size() as usize);
            file.read_to_end(&mut data)?;
            entries.insert(name, data);
        }
        Ok(Package { entries })
    }

    /// Serialise the package to zip bytes.
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        let mut cursor = Cursor::new(Vec::new());
        {
            let mut writer = zip::ZipWriter::new(&mut cursor);
            let options = zip::write::SimpleFileOptions::default()
                .compression_method(zip::CompressionMethod::Deflated)
                .last_modified_time(zip::DateTime::default())
                .unix_permissions(0o644);
            for (name, data) in &self.entries {
                writer.start_file(name.as_str(), options).map_err(zip_err)?;
                writer.write_all(data)?;
            }
            writer.finish().map_err(zip_err)?;
        }
        Ok(cursor.into_inner())
    }

    pub fn has(&self, name: &str) -> bool {
        self.entries.contains_key(name)
    }

    pub fn get(&self, name: &str) -> Option<&[u8]> {
        self.entries.get(name).map(|data| data.as_slice())
    }

    pub fn get_text(&self, name: &str) -> Option<String> {
        self.entries
            .get(name)
            .and_then(|data| String::from_utf8(data.clone()).ok())
    }

    pub fn set(&mut self, name: &str, data: Vec<u8>) {
        self.entries.insert(name.to_string(), data);
    }

    pub fn remove(&mut self, name: &str) -> Option<Vec<u8>> {
        self.entries.remove(name)
    }

    pub fn set_text(&mut self, name: &str, text: &str) {
        self.entries.insert(name.to_string(), text.as_bytes().to_vec());
    }

    pub fn names(&self) -> impl Iterator<Item = &str> {
        self.entries.keys().map(|s| s.as_str())
    }

    /// First free part name of the form `{dir}/{stem}{n}.{ext}`.
    pub fn next_part_name(&self, dir: &str, stem: &str, ext: &str) -> String {
        let mut n = 1usize;
        loop {
            let name = format!("{dir}/{stem}{n}.{ext}");
            if !self.has(&name) {
                return name;
            }
            n += 1;
        }
    }

    // -- content types ---------------------------------------------------

    fn content_types(&self) -> Result<ContentTypes> {
        let text = self
            .get_text("[Content_Types].xml")
            .ok_or_else(|| PptxError::Invalid("package has no content types part".into()))?;
        ContentTypes::parse(&text)
    }

    fn store_content_types(&mut self, types: &ContentTypes) {
        self.set_text("[Content_Types].xml", &types.render());
    }

    /// Drop an `Override` content type when a part is removed.
    pub fn remove_override_type(&mut self, part: &str) -> Result<()> {
        let mut types = self.content_types()?;
        types.remove_override(part);
        self.store_content_types(&types);
        Ok(())
    }

    /// Ensure an `Override` content type for a part (leading slash optional).
    pub fn ensure_override_type(&mut self, part: &str, content_type: &str) -> Result<()> {
        let mut types = self.content_types()?;
        types.ensure_override(part, content_type);
        self.store_content_types(&types);
        Ok(())
    }

    /// Make sure `part` with extension `ext` is typed `content_type`,
    /// preferring a `Default` entry and falling back to an `Override`.
    pub fn ensure_media_type(&mut self, part: &str, ext: &str, content_type: &str) -> Result<()> {
        let mut types = self.content_types()?;
        if !types.ensure_default(ext, content_type) {
            types.ensure_override(part, content_type);
        }
        self.store_content_types(&types);
        Ok(())
    }

    // -- relationships ---------------------------------------------------

    /// Relationships of `source_part` (empty string for the package root).
    pub fn relationships(&self, source_part: &str) -> Result<Vec<Relationship>> {
        let rels_name = rels_part_name(source_part);
        match self.get_text(&rels_name) {
            Some(text) => parse_relationships(&text),
            None => Ok(Vec::new()),
        }
    }

    /// Point an existing relationship at a different package part.
    pub fn set_relationship_target(
        &mut self,
        source_part: &str,
        rel_id: &str,
        target_part: &str,
    ) -> Result<()> {
        let rels_name = rels_part_name(source_part);
        let text = self
            .get_text(&rels_name)
            .ok_or_else(|| PptxError::Invalid(format!("missing relationships part {rels_name}")))?;
        let mut rels = parse_relationships(&text)?;
        let rel = rels
            .iter_mut()
            .find(|rel| rel.id == rel_id)
            .ok_or_else(|| PptxError::Invalid(format!("relationship {rel_id} not found in {rels_name}")))?;
        rel.target = relative_target(source_part, target_part);
        self.set_text(&rels_name, &render_relationships(&rels));
        Ok(())
    }

    /// Remove one relationship from `source_part`; missing relationships are ignored.
    pub fn remove_relationship(&mut self, source_part: &str, rel_id: &str) -> Result<()> {
        let rels_name = rels_part_name(source_part);
        let Some(text) = self.get_text(&rels_name) else {
            return Ok(());
        };
        let mut rels = parse_relationships(&text)?;
        let before = rels.len();
        rels.retain(|rel| rel.id != rel_id);
        if rels.len() != before {
            self.set_text(&rels_name, &render_relationships(&rels));
        }
        Ok(())
    }

    /// Whether any relationship in the package points at `part`.
    pub fn is_part_referenced(&self, part: &str) -> Result<bool> {
        for name in self.entries.keys() {
            if !name.ends_with(".rels") {
                continue;
            }
            let source = if name == "_rels/.rels" {
                String::new()
            } else {
                let stem = name.trim_end_matches(".rels");
                match stem.rsplit_once("/_rels/") {
                    Some((dir, base)) => format!("{dir}/{base}"),
                    None => stem.trim_start_matches("_rels/").to_string(),
                }
            };
            for rel in self.relationships(&source)? {
                if resolve_target(&source, &rel.target) == part {
                    return Ok(true);
                }
            }
        }
        Ok(false)
    }

    /// Add a relationship from `source_part` to `target_part` and return its
    /// relationship id.  An existing relationship with the same type and
    /// resolved target is reused.
    pub fn add_relationship(
        &mut self,
        source_part: &str,
        rel_type: &str,
        target_part: &str,
    ) -> Result<String> {
        let rels_name = rels_part_name(source_part);
        let mut rels = match self.get_text(&rels_name) {
            Some(text) => parse_relationships(&text)?,
            None => Vec::new(),
        };
        for rel in &rels {
            if rel.rel_type == rel_type && resolve_target(source_part, &rel.target) == target_part {
                return Ok(rel.id.clone());
            }
        }
        let mut max_id = 0usize;
        for rel in &rels {
            if let Some(rest) = rel.id.strip_prefix("rId") {
                if let Ok(value) = rest.parse::<usize>() {
                    max_id = max_id.max(value);
                }
            }
        }
        let id = format!("rId{}", max_id + 1);
        rels.push(Relationship {
            id: id.clone(),
            rel_type: rel_type.to_string(),
            target: relative_target(source_part, target_part),
        });
        self.set_text(&rels_name, &render_relationships(&rels));
        if !rels_name.is_empty() {
            let mut types = self.content_types()?;
            types.ensure_default("rels", CT_RELS);
            self.store_content_types(&types);
        }
        Ok(id)
    }
}

#[derive(Debug, Clone)]
struct ContentTypes {
    defaults: Vec<(String, String)>,
    overrides: Vec<(String, String)>,
}

impl ContentTypes {
    fn parse(text: &str) -> Result<ContentTypes> {
        let text = text.trim_start_matches('\u{feff}');
        // Tolerate a stray element before the <Types> root written by older
        // releases by starting at the root element itself and keeping any
        // default entries found before it.
        let mut prefix_defaults: Vec<(String, String)> = Vec::new();
        let doc = match roxmltree::Document::parse(text) {
            Ok(doc) => doc,
            Err(error) => match text.find("<Types") {
                Some(pos) => {
                    for chunk in text[..pos].split("<Default ").skip(1) {
                        let attr = |name: &str| -> Option<String> {
                            let needle = format!("{name}=\"");
                            let start = chunk.find(&needle)? + needle.len();
                            let rest = &chunk[start..];
                            let end = rest.find('"')?;
                            Some(rest[..end].to_string())
                        };
                        if let (Some(ext), Some(ct)) = (attr("Extension"), attr("ContentType")) {
                            prefix_defaults.push((ext, ct));
                        }
                    }
                    roxmltree::Document::parse(&text[pos..])
                        .map_err(|e| PptxError::Xml(e.to_string()))?
                }
                None => return Err(PptxError::Xml(error.to_string())),
            },
        };
        let mut defaults = Vec::new();
        let mut overrides = Vec::new();
        for node in doc.root_element().children().filter(|n| n.is_element()) {
            match node.tag_name().name() {
                "Default" => {
                    if let (Some(ext), Some(ct)) =
                        (node.attribute("Extension"), node.attribute("ContentType"))
                    {
                        defaults.push((ext.to_string(), ct.to_string()));
                    }
                }
                "Override" => {
                    if let (Some(part), Some(ct)) =
                        (node.attribute("PartName"), node.attribute("ContentType"))
                    {
                        overrides.push((part.to_string(), ct.to_string()));
                    }
                }
                _ => {}
            }
        }
        for (ext, ct) in prefix_defaults {
            if !defaults
                .iter()
                .any(|(existing, _)| existing.eq_ignore_ascii_case(&ext))
            {
                defaults.push((ext, ct));
            }
        }
        Ok(ContentTypes { defaults, overrides })
    }

    fn render(&self) -> String {
        let mut out = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Types xmlns=\"{NS_CONTENT_TYPES}\">"
        );
        for (ext, ct) in &self.defaults {
            out.push_str(&format!(
                "<Default Extension=\"{}\" ContentType=\"{}\"/>",
                escape_attr(ext),
                escape_attr(ct)
            ));
        }
        for (part, ct) in &self.overrides {
            out.push_str(&format!(
                "<Override PartName=\"{}\" ContentType=\"{}\"/>",
                escape_attr(part),
                escape_attr(ct)
            ));
        }
        out.push_str("</Types>");
        out
    }

    fn ensure_default(&mut self, ext: &str, content_type: &str) -> bool {
        let wanted_ext = ext.trim_start_matches('.').to_ascii_lowercase();
        for (existing_ext, existing_ct) in &mut self.defaults {
            if existing_ext.to_ascii_lowercase() == wanted_ext {
                if existing_ct == content_type {
                    return true;
                }
                // A different default exists for this extension; report that
                // a part-level override is needed instead of replacing it.
                return false;
            }
        }
        self.defaults.push((wanted_ext, content_type.to_string()));
        true
    }

    fn remove_override(&mut self, part: &str) {
        let wanted = if part.starts_with('/') {
            part.to_string()
        } else {
            format!("/{part}")
        };
        self.overrides
            .retain(|(existing, _)| !existing.eq_ignore_ascii_case(&wanted));
    }

    fn ensure_override(&mut self, part: &str, content_type: &str) {
        let wanted = if part.starts_with('/') {
            part.to_string()
        } else {
            format!("/{part}")
        };
        for (existing_part, existing_ct) in &mut self.overrides {
            if existing_part.eq_ignore_ascii_case(&wanted) {
                *existing_ct = content_type.to_string();
                return;
            }
        }
        self.overrides.push((wanted, content_type.to_string()));
    }
}

/// Relationship part name for a source part (empty source = package root).
pub fn rels_part_name(source_part: &str) -> String {
    if source_part.is_empty() {
        return "_rels/.rels".to_string();
    }
    match source_part.rsplit_once('/') {
        Some((dir, base)) => format!("{dir}/_rels/{base}.rels"),
        None => format!("_rels/{source_part}.rels"),
    }
}

fn parse_relationships(text: &str) -> Result<Vec<Relationship>> {
    let text = text.trim_start_matches('\u{feff}');
    let doc = roxmltree::Document::parse(text).map_err(|e| PptxError::Xml(e.to_string()))?;
    let mut out = Vec::new();
    for node in doc.root_element().children().filter(|n| n.is_element()) {
        if node.tag_name().name() != "Relationship" {
            continue;
        }
        out.push(Relationship {
            id: node.attribute("Id").unwrap_or("").to_string(),
            rel_type: node.attribute("Type").unwrap_or("").to_string(),
            target: node.attribute("Target").unwrap_or("").to_string(),
        });
    }
    Ok(out)
}

fn render_relationships(rels: &[Relationship]) -> String {
    let mut out = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Relationships xmlns=\"{NS_RELATIONSHIPS}\">"
    );
    for rel in rels {
        out.push_str(&format!(
            "<Relationship Id=\"{}\" Type=\"{}\" Target=\"{}\"/>",
            escape_attr(&rel.id),
            escape_attr(&rel.rel_type),
            escape_attr(&rel.target)
        ));
    }
    out.push_str("</Relationships>");
    out
}

/// Normalise a relationship target to a package part name.
pub fn resolve_target(source_part: &str, target: &str) -> String {
    if let Some(stripped) = target.strip_prefix('/') {
        return normalize_part(stripped);
    }
    let base = match source_part.rsplit_once('/') {
        Some((dir, _)) => dir,
        None => "",
    };
    let joined = if base.is_empty() {
        target.to_string()
    } else {
        format!("{base}/{target}")
    };
    normalize_part(&joined)
}

fn normalize_part(path: &str) -> String {
    let mut parts: Vec<&str> = Vec::new();
    for piece in path.split('/') {
        match piece {
            "" | "." => {}
            ".." => {
                parts.pop();
            }
            other => parts.push(other),
        }
    }
    parts.join("/")
}

/// Relative target path from `source_part` to `target_part`.
pub fn relative_target(source_part: &str, target_part: &str) -> String {
    let src: Vec<&str> = source_part.split('/').filter(|s| !s.is_empty()).collect();
    let tgt: Vec<&str> = target_part.split('/').filter(|s| !s.is_empty()).collect();
    let src_dir = &src[..src.len().saturating_sub(1)];
    let mut common = 0usize;
    while common < src_dir.len() && common + 1 < tgt.len() && src_dir[common] == tgt[common] {
        common += 1;
    }
    let mut out = String::new();
    for _ in common..src_dir.len() {
        out.push_str("../");
    }
    out.push_str(&tgt[common..].join("/"));
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn relative_and_resolved_targets() {
        assert_eq!(
            relative_target("ppt/slides/slide1.xml", "ppt/embeddings/oleObject1.bin"),
            "../embeddings/oleObject1.bin"
        );
        assert_eq!(
            relative_target("ppt/slides/slide1.xml", "ppt/media/image1.emf"),
            "../media/image1.emf"
        );
        assert_eq!(
            relative_target("ppt/presentation.xml", "ppt/slides/slide2.xml"),
            "slides/slide2.xml"
        );
        assert_eq!(
            resolve_target("ppt/slides/slide1.xml", "../embeddings/oleObject1.bin"),
            "ppt/embeddings/oleObject1.bin"
        );
        assert_eq!(
            resolve_target("ppt/presentation.xml", "slides/slide2.xml"),
            "ppt/slides/slide2.xml"
        );
        assert_eq!(rels_part_name("ppt/slides/slide1.xml"), "ppt/slides/_rels/slide1.xml.rels");
        assert_eq!(rels_part_name(""), "_rels/.rels");
    }

    #[test]
    fn content_types_keep_existing_defaults_and_add_overrides() {
        let xml = "<?xml version=\"1.0\"?><Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"><Default Extension=\"bin\" ContentType=\"application/vnd.openxmlformats-officedocument.presentationml.printerSettings\"/><Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/><Override PartName=\"/ppt/presentation.xml\" ContentType=\"application/xml\"/></Types>";
        let mut types = ContentTypes::parse(xml).expect("parse");
        assert!(!types.ensure_default("bin", CT_OLE_OBJECT));
        types.ensure_override("/ppt/embeddings/oleObject1.bin", CT_OLE_OBJECT);
        assert!(types.ensure_default("emf", "image/x-emf"));
        assert!(types.ensure_default("emf", "image/x-emf"));
        let rendered = types.render();
        assert!(rendered.contains("<Default Extension=\"emf\" ContentType=\"image/x-emf\"/>"));
        assert!(rendered.contains(
            "<Override PartName=\"/ppt/embeddings/oleObject1.bin\" ContentType=\"application/vnd.openxmlformats-officedocument.oleObject\"/>"
        ));
        // Re-parsing the rendered XML yields the same entries.
        let again = ContentTypes::parse(&rendered).expect("reparse");
        assert_eq!(again.defaults.len(), 3);
        assert_eq!(again.overrides.len(), 2);
    }
}
