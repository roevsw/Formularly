//! OOXML packaging helpers on top of [`super::patcher::PackagePatcher`].
//!
//! The helpers cover the package conventions shared by `.docx` and `.pptx`
//! files: content types, relationships, part naming and structural validation.

use std::collections::BTreeMap;

use serde_json::{json, Value};

use super::errors::ZipStreamError;
use super::format::{validate_part_name, METHOD_DEFLATED};
use super::patcher::{PackagePatcher, PatcherOptions};
use crate::guard::xmlsafe::{local_name, namespace_of, parse_xml, XmlElement};

pub const CT_NAME: &str = "[Content_Types].xml";
pub const CT_NS: &str = "http://schemas.openxmlformats.org/package/2006/content-types";
pub const PR_NS: &str = "http://schemas.openxmlformats.org/package/2006/relationships";
pub const REL_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
pub const CT_RELS: &str = "application/vnd.openxmlformats-package.relationships+xml";
pub const CT_XML: &str = "application/xml";

const KNOWN_NAMESPACES: [(&str, &str); 10] = [
    ("http://schemas.openxmlformats.org/wordprocessingml/2006/main", "w"),
    ("http://schemas.openxmlformats.org/officeDocument/2006/math", "m"),
    ("http://schemas.openxmlformats.org/officeDocument/2006/relationships", "r"),
    ("http://schemas.openxmlformats.org/drawingml/2006/main", "a"),
    ("http://schemas.openxmlformats.org/drawingml/2006/picture", "pic"),
    ("http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing", "wp"),
    ("http://schemas.openxmlformats.org/presentationml/2006/main", "p"),
    ("http://schemas.openxmlformats.org/markup-compatibility/2006", "mc"),
    ("urn:openmath:eq:1", "meq"),
    ("http://www.w3.org/XML/1998/namespace", "xml"),
];

// ---------------------------------------------------------------------------
// path helpers
// ---------------------------------------------------------------------------

fn posix_split(part: &str) -> (&str, &str) {
    match part.rfind('/') {
        Some(index) => (&part[..index], &part[index + 1..]),
        None => ("", part),
    }
}

fn posix_dirname(part: &str) -> &str {
    posix_split(part).0
}

fn posix_normpath(path: &str) -> String {
    let absolute = path.starts_with('/');
    let mut stack: Vec<&str> = Vec::new();
    for segment in path.split('/') {
        match segment {
            "" | "." => {}
            ".." => {
                if let Some(last) = stack.last() {
                    if *last != ".." {
                        stack.pop();
                        continue;
                    }
                }
                stack.push("..");
            }
            other => stack.push(other),
        }
    }
    let joined = stack.join("/");
    if absolute {
        format!("/{}", joined)
    } else if joined.is_empty() {
        ".".to_string()
    } else {
        joined
    }
}

pub fn rels_part_name(part: &str) -> String {
    if part.is_empty() {
        return "_rels/.rels".to_string();
    }
    let (dir, base) = posix_split(part);
    let name = format!("{}.rels", base);
    if dir.is_empty() {
        format!("_rels/{}", name)
    } else {
        format!("{}/_rels/{}", dir, name)
    }
}

pub fn source_from_rels(rels_name: &str) -> Option<String> {
    if rels_name == "_rels/.rels" {
        return Some(String::new());
    }
    let (dir, base) = posix_split(rels_name);
    let dir_base = dir.rsplit('/').next().unwrap_or("");
    if dir_base != "_rels" || !base.ends_with(".rels") {
        return None;
    }
    let parent = dir.rsplit_once('/').map(|(p, _)| p).unwrap_or("");
    let name = &base[..base.len() - ".rels".len()];
    if parent.is_empty() {
        Some(name.to_string())
    } else {
        Some(format!("{}/{}", parent, name))
    }
}

pub fn resolve_part_name(source_part: &str, target: &str) -> String {
    if let Some(stripped) = target.strip_prefix('/') {
        return stripped.to_string();
    }
    let base = if source_part.is_empty() { "" } else { posix_dirname(source_part) };
    let joined = if base.is_empty() {
        target.to_string()
    } else {
        format!("{}/{}", base, target)
    };
    posix_normpath(&joined)
}

fn relative_path(target: &str, base: &str) -> String {
    let target_parts: Vec<&str> = target.split('/').collect();
    let base_parts: Vec<&str> = base.split('/').collect();
    let mut common = 0usize;
    while common < target_parts.len() && common < base_parts.len() && target_parts[common] == base_parts[common] {
        common += 1;
    }
    let mut parts: Vec<&str> = Vec::new();
    for _ in common..base_parts.len() {
        parts.push("..");
    }
    parts.extend_from_slice(&target_parts[common..]);
    if parts.is_empty() {
        ".".to_string()
    } else {
        parts.join("/")
    }
}

pub fn relative_target(source_part: &str, target_part: &str) -> String {
    let base = if source_part.is_empty() { "" } else { posix_dirname(source_part) };
    if base.is_empty() {
        return target_part.to_string();
    }
    relative_path(target_part, base)
}

fn escape_attr(value: &str) -> String {
    let escaped = value
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\r', "&#13;")
        .replace('\n', "&#10;")
        .replace('\t', "&#9;");
    format!("\"{}\"", escaped)
}

fn escape_text(value: &str) -> String {
    value.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

/// Parse a package XML part without DTD or entity expansion.
pub fn parse_xml_bytes(data: &[u8], part: &str) -> Result<XmlElement, ZipStreamError> {
    let head = &data[..data.len().min(4096)];
    if head.windows(9).any(|w| w == b"<!DOCTYPE") || head.windows(8).any(|w| w == b"<!ENTITY") {
        return Err(ZipStreamError::format(format!(
            "DTD and entity declarations are not allowed: {}",
            if part.is_empty() { "XML part" } else { part }
        )));
    }
    parse_xml(data, None).map_err(|err| {
        ZipStreamError::format(format!(
            "XML parse error in {}: {}",
            if part.is_empty() { "XML part" } else { part },
            err
        ))
    })
}

fn collect_namespaces(node: &XmlElement, out: &mut Vec<String>) {
    let ns = namespace_of(&node.tag);
    if !ns.is_empty() && !out.iter().any(|u| u == ns) {
        out.push(ns.to_string());
    }
    for key in node.attrs.keys() {
        let ans = namespace_of(key);
        if !ans.is_empty() && ans != "http://www.w3.org/XML/1998/namespace" && !out.iter().any(|u| u == &ans) {
            out.push(ans.to_string());
        }
    }
    for child in &node.children {
        collect_namespaces(child, out);
    }
}

fn attr_prefix(ns: &str, prefixes: &BTreeMap<String, String>) -> String {
    if ns == "http://www.w3.org/XML/1998/namespace" {
        return "xml".to_string();
    }
    prefixes.get(ns).cloned().unwrap_or_else(|| "ns".to_string())
}

/// Serialise an XML tree using default namespaces for elements and prefixes
/// from the OOXML conventions for namespaced attributes.
pub fn serialize_xml_bytes(root: &XmlElement, xml_declaration: bool) -> Vec<u8> {
    let mut namespaces: Vec<String> = Vec::new();
    collect_namespaces(root, &mut namespaces);
    let mut prefixes: BTreeMap<String, String> = BTreeMap::new();
    let mut next = 0usize;
    for uri in &namespaces {
        if let Some((_, prefix)) = KNOWN_NAMESPACES.iter().find(|(u, _)| u == uri) {
            prefixes.insert(uri.clone(), prefix.to_string());
        } else {
            prefixes.insert(uri.clone(), format!("ns{}", next));
            next += 1;
        }
    }
    let mut out = String::new();
    if xml_declaration {
        out.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
    }
    let root_ns = namespace_of(&root.tag);
    out.push('<');
    out.push_str(local_name(&root.tag));
    if !root_ns.is_empty() {
        out.push_str(&format!(" xmlns={}", escape_attr(root_ns)));
    }
    for uri in &namespaces {
        if uri == root_ns {
            // The default declaration covers elements; namespaced attributes
            // still need a prefix binding.
            if root.attrs.keys().any(|k| namespace_of(k) == uri) {
                let prefix = attr_prefix(uri, &prefixes);
                if prefix != "xml" {
                    out.push_str(&format!(" xmlns:{}={}", prefix, escape_attr(uri)));
                }
            }
            continue;
        }
        let prefix = attr_prefix(uri, &prefixes);
        if prefix != "xml" {
            out.push_str(&format!(" xmlns:{}={}", prefix, escape_attr(uri)));
        }
    }
    write_attrs_and_children(root, &prefixes, &mut out, root_ns);
    out.into_bytes()
}

fn write_attrs_and_children(
    node: &XmlElement,
    prefixes: &BTreeMap<String, String>,
    out: &mut String,
    default_ns: &str,
) {
    for (key, value) in &node.attrs {
        let ns = namespace_of(key);
        let local = local_name(key);
        let name = if ns.is_empty() {
            local.to_string()
        } else {
            format!("{}:{}", attr_prefix(ns, prefixes), local)
        };
        out.push(' ');
        out.push_str(&name);
        out.push('=');
        out.push_str(&escape_attr(value));
    }
    if node.children.is_empty() && node.text.is_empty() {
        out.push_str("/>");
        return;
    }
    out.push('>');
    if !node.text.is_empty() {
        out.push_str(&escape_text(&node.text));
    }
    for child in &node.children {
        let child_ns = namespace_of(&child.tag);
        out.push('<');
        out.push_str(local_name(&child.tag));
        if child_ns != default_ns {
            out.push_str(&format!(" xmlns={}", escape_attr(child_ns)));
        }
        write_attrs_and_children(child, prefixes, out, child_ns);
        if !child.tail.is_empty() {
            out.push_str(&escape_text(&child.tail));
        }
    }
    out.push_str("</");
    out.push_str(local_name(&node.tag));
    out.push('>');
}

// ---------------------------------------------------------------------------
// Package store abstraction
// ---------------------------------------------------------------------------

pub trait PackageStore {
    fn has(&self, name: &str) -> bool;
    fn read_bytes(&mut self, name: &str, max_bytes: Option<u64>, verify_crc: bool) -> Result<Vec<u8>, ZipStreamError>;
    fn write_bytes(&mut self, name: &str, data: &[u8], compress_type: u16) -> Result<bool, ZipStreamError>;
    fn names(&self, include_dirs: bool) -> Vec<String>;
}

impl PackageStore for PackagePatcher {
    fn has(&self, name: &str) -> bool {
        PackagePatcher::has(self, name)
    }
    fn read_bytes(&mut self, name: &str, max_bytes: Option<u64>, verify_crc: bool) -> Result<Vec<u8>, ZipStreamError> {
        PackagePatcher::read_bytes(self, name, max_bytes, verify_crc)
    }
    fn write_bytes(&mut self, name: &str, data: &[u8], compress_type: u16) -> Result<bool, ZipStreamError> {
        PackagePatcher::write_bytes(self, name, data, compress_type)
    }
    fn names(&self, include_dirs: bool) -> Vec<String> {
        PackagePatcher::names(self, include_dirs)
    }
}

// ---------------------------------------------------------------------------
// [Content_Types].xml
// ---------------------------------------------------------------------------

/// Read/write view of a package's `[Content_Types].xml` part.
#[derive(Debug, Clone, Default)]
pub struct ContentTypes {
    pub name: String,
    defaults: BTreeMap<String, String>,
    overrides: BTreeMap<String, String>,
}

impl ContentTypes {
    pub fn load(package: &mut dyn PackageStore) -> Result<Self, ZipStreamError> {
        let mut ct = ContentTypes { name: CT_NAME.to_string(), defaults: BTreeMap::new(), overrides: BTreeMap::new() };
        if !package.has(CT_NAME) {
            return Ok(ct);
        }
        let data = package.read_bytes(CT_NAME, None, true)?;
        let root = parse_xml_bytes(&data, CT_NAME)?;
        if root.tag != format!("{{{}}}Types", CT_NS) {
            return Err(ZipStreamError::format(format!("{}: unexpected root element {:?}", CT_NAME, root.tag)));
        }
        for child in &root.children {
            if child.tag == format!("{{{}}}Default", CT_NS) {
                let ext = child.attrs.get("Extension").cloned().unwrap_or_default().to_lowercase();
                let ctype = child.attrs.get("ContentType").cloned().unwrap_or_default();
                if !ext.is_empty() {
                    ct.defaults.insert(ext, ctype);
                }
            } else if child.tag == format!("{{{}}}Override", CT_NS) {
                let part = child.attrs.get("PartName").cloned().unwrap_or_default();
                let ctype = child.attrs.get("ContentType").cloned().unwrap_or_default();
                if !part.is_empty() {
                    ct.overrides.insert(part, ctype);
                }
            }
        }
        Ok(ct)
    }

    pub fn serialize(&self) -> Vec<u8> {
        let mut out = String::from("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n");
        out.push_str(&format!("<Types xmlns=\"{}\">", CT_NS));
        for (ext, ctype) in &self.defaults {
            out.push_str(&format!(
                "<Default Extension={} ContentType={}/>",
                escape_attr(ext),
                escape_attr(ctype)
            ));
        }
        for (part, ctype) in &self.overrides {
            out.push_str(&format!(
                "<Override PartName={} ContentType={}/>",
                escape_attr(part),
                escape_attr(ctype)
            ));
        }
        out.push_str("</Types>");
        out.into_bytes()
    }

    fn save(&self, package: &mut dyn PackageStore) -> Result<(), ZipStreamError> {
        package.write_bytes(CT_NAME, &self.serialize(), METHOD_DEFLATED)?;
        Ok(())
    }

    pub fn ensure_default(&mut self, package: &mut dyn PackageStore, ext: &str, content_type: &str) -> Result<(), ZipStreamError> {
        let ext = ext.trim_start_matches('.').to_lowercase();
        if ext.is_empty() {
            return Err(ZipStreamError::invalid("extension must not be empty"));
        }
        if self.defaults.get(&ext).map(|v| v.as_str()) == Some(content_type) {
            return Ok(());
        }
        self.defaults.insert(ext, content_type.to_string());
        self.save(package)
    }

    pub fn ensure_override(&mut self, package: &mut dyn PackageStore, partname: &str, content_type: &str) -> Result<(), ZipStreamError> {
        let partname = if partname.starts_with('/') { partname.to_string() } else { format!("/{}", partname) };
        if self.overrides.get(&partname).map(|v| v.as_str()) == Some(content_type) {
            return Ok(());
        }
        self.overrides.insert(partname, content_type.to_string());
        self.save(package)
    }

    pub fn remove_override(&mut self, package: &mut dyn PackageStore, partname: &str) -> Result<bool, ZipStreamError> {
        let partname = if partname.starts_with('/') { partname.to_string() } else { format!("/{}", partname) };
        if self.overrides.remove(&partname).is_some() {
            self.save(package)?;
            return Ok(true);
        }
        Ok(false)
    }

    pub fn defaults(&self) -> BTreeMap<String, String> {
        self.defaults.clone()
    }

    pub fn overrides(&self) -> BTreeMap<String, String> {
        self.overrides.clone()
    }

    pub fn content_type(&self, partname: &str) -> Option<String> {
        let normalized = format!("/{}", partname.trim_start_matches('/'));
        if let Some(value) = self.overrides.get(&normalized) {
            return Some(value.clone());
        }
        let lowered = normalized.to_lowercase();
        for (key, value) in &self.overrides {
            if key.to_lowercase() == lowered {
                return Some(value.clone());
            }
        }
        let ext = normalized
            .rsplit('/')
            .next()
            .and_then(|name| name.rsplit_once('.').map(|(_, ext)| ext.to_lowercase()))
            .unwrap_or_default();
        self.defaults.get(&ext).cloned()
    }
}

// ---------------------------------------------------------------------------
// relationships
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Relationship {
    pub id: String,
    pub rel_type: String,
    pub target: String,
    pub target_mode: Option<String>,
}

impl Relationship {
    pub fn to_json(&self) -> Value {
        json!({
            "id": self.id,
            "type": self.rel_type,
            "target": self.target,
            "target_mode": self.target_mode,
        })
    }
}

/// Read/write view of one `.rels` part.
#[derive(Debug, Clone)]
pub struct Relationships {
    pub source_part: String,
    pub name: String,
    items: Vec<Relationship>,
}

impl Relationships {
    pub fn load(package: &mut dyn PackageStore, source_part: &str) -> Result<Self, ZipStreamError> {
        let name = rels_part_name(source_part);
        let mut rels = Relationships { source_part: source_part.to_string(), name: name.clone(), items: Vec::new() };
        if !package.has(&name) {
            return Ok(rels);
        }
        let data = package.read_bytes(&name, None, true)?;
        let root = parse_xml_bytes(&data, &name)?;
        if root.tag != format!("{{{}}}Relationships", PR_NS) {
            return Err(ZipStreamError::format(format!("{}: unexpected root element {:?}", name, root.tag)));
        }
        for child in &root.children {
            if child.tag != format!("{{{}}}Relationship", PR_NS) {
                continue;
            }
            rels.items.push(Relationship {
                id: child.attrs.get("Id").cloned().unwrap_or_default(),
                rel_type: child.attrs.get("Type").cloned().unwrap_or_default(),
                target: child.attrs.get("Target").cloned().unwrap_or_default(),
                target_mode: child.attrs.get("TargetMode").cloned(),
            });
        }
        Ok(rels)
    }

    pub fn serialize(&self) -> Vec<u8> {
        let mut out = String::from("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n");
        out.push_str(&format!("<Relationships xmlns=\"{}\">", PR_NS));
        for item in &self.items {
            let mut attrs = format!(
                "Id={} Type={} Target={}",
                escape_attr(&item.id),
                escape_attr(&item.rel_type),
                escape_attr(&item.target)
            );
            if let Some(mode) = &item.target_mode {
                if !mode.is_empty() {
                    attrs.push_str(&format!(" TargetMode={}", escape_attr(mode)));
                }
            }
            out.push_str(&format!("<Relationship {}/>", attrs));
        }
        out.push_str("</Relationships>");
        out.into_bytes()
    }

    fn save(&self, package: &mut dyn PackageStore) -> Result<(), ZipStreamError> {
        package.write_bytes(&self.name, &self.serialize(), METHOD_DEFLATED)?;
        Ok(())
    }

    pub fn items(&self) -> Vec<Relationship> {
        self.items.clone()
    }

    pub fn next_rid(&self) -> String {
        let mut n = 1usize;
        loop {
            let candidate = format!("rId{}", n);
            if !self.items.iter().any(|item| item.id == candidate) {
                return candidate;
            }
            n += 1;
        }
    }

    pub fn add(
        &mut self,
        package: &mut dyn PackageStore,
        rel_type: &str,
        target: &str,
        target_mode: Option<&str>,
        rid: Option<&str>,
    ) -> Result<String, ZipStreamError> {
        let id = match rid {
            Some(value) => value.to_string(),
            None => self.next_rid(),
        };
        self.items.push(Relationship {
            id: id.clone(),
            rel_type: rel_type.to_string(),
            target: target.to_string(),
            target_mode: target_mode.map(|s| s.to_string()),
        });
        self.save(package)?;
        Ok(id)
    }

    pub fn find(&self, rel_type: Option<&str>, target: Option<&str>) -> Vec<Relationship> {
        self.items
            .iter()
            .filter(|item| rel_type.map(|t| item.rel_type == t).unwrap_or(true))
            .filter(|item| target.map(|t| item.target == t).unwrap_or(true))
            .cloned()
            .collect()
    }

    pub fn ensure(
        &mut self,
        package: &mut dyn PackageStore,
        rel_type: &str,
        target: &str,
        target_mode: Option<&str>,
    ) -> Result<String, ZipStreamError> {
        for item in &self.items {
            if item.rel_type == rel_type && item.target == target && item.target_mode.as_deref() == target_mode {
                return Ok(item.id.clone());
            }
        }
        self.add(package, rel_type, target, target_mode, None)
    }

    pub fn ensure_part_rel(&mut self, package: &mut dyn PackageStore, rel_type: &str, target_part: &str) -> Result<String, ZipStreamError> {
        let target = relative_target(&self.source_part, target_part);
        self.ensure(package, rel_type, &target, None)
    }

    pub fn resolve_part(&self, rid: &str) -> Option<String> {
        for item in &self.items {
            if item.id == rid {
                if item.target_mode.as_deref() == Some("External") {
                    return None;
                }
                return Some(resolve_part_name(&self.source_part, &item.target));
            }
        }
        None
    }

    pub fn remove(&mut self, package: &mut dyn PackageStore, rid: &str) -> Result<bool, ZipStreamError> {
        let before = self.items.len();
        self.items.retain(|item| item.id != rid);
        if self.items.len() == before {
            return Ok(false);
        }
        self.save(package)?;
        Ok(true)
    }

    pub fn remove_target(&mut self, package: &mut dyn PackageStore, target: &str) -> Result<usize, ZipStreamError> {
        let before = self.items.len();
        self.items.retain(|item| item.target != target);
        let removed = before - self.items.len();
        if removed > 0 {
            self.save(package)?;
        }
        Ok(removed)
    }
}

// ---------------------------------------------------------------------------
// package facade
// ---------------------------------------------------------------------------

/// Streaming package patcher with OOXML content-type and relationship helpers.
pub struct OoxmlPackage {
    pub patcher: PackagePatcher,
}

impl OoxmlPackage {
    pub fn open(source: Option<&std::path::Path>, options: PatcherOptions) -> Result<Self, ZipStreamError> {
        Ok(Self { patcher: PackagePatcher::open(source, options)? })
    }

    pub fn from_bytes(data: &[u8], options: PatcherOptions) -> Result<Self, ZipStreamError> {
        Ok(Self { patcher: PackagePatcher::from_bytes(data, options)? })
    }

    pub fn content_types(&mut self) -> Result<ContentTypes, ZipStreamError> {
        ContentTypes::load(&mut self.patcher)
    }

    pub fn commit(
        &mut self,
        output: Option<&std::path::Path>,
        verify: bool,
        comment: Option<&[u8]>,
        fsync: bool,
    ) -> Result<std::path::PathBuf, ZipStreamError> {
        self.patcher.commit(output, verify, comment, fsync)
    }

    pub fn save(&mut self, output: Option<&std::path::Path>) -> Result<std::path::PathBuf, ZipStreamError> {
        self.patcher.save(output)
    }

    pub fn names(&self, include_dirs: bool) -> Vec<String> {
        self.patcher.names(include_dirs)
    }

    pub fn has(&self, name: &str) -> bool {
        self.patcher.has(name)
    }

    pub fn read_bytes(&mut self, name: &str, max_bytes: Option<u64>, verify_crc: bool) -> Result<Vec<u8>, ZipStreamError> {
        self.patcher.read_bytes(name, max_bytes, verify_crc)
    }

    pub fn write_bytes(&mut self, name: &str, data: &[u8], compress_type: u16) -> Result<bool, ZipStreamError> {
        self.patcher.write_bytes(name, data, compress_type)
    }

    pub fn delete(&mut self, name: &str) -> bool {
        self.patcher.delete(name)
    }

    pub fn set_comment(&mut self, comment: Option<&[u8]>) -> Result<(), ZipStreamError> {
        self.patcher.set_comment(comment)
    }

    pub fn close(&mut self) {
        self.patcher.close();
    }

    pub fn rels(&mut self, source_part: &str) -> Result<Relationships, ZipStreamError> {
        Relationships::load(&mut self.patcher, source_part)
    }

    pub fn next_free_name(&self, prefix: &str, suffix: &str, start: usize) -> String {
        let used = self.patcher.names(true);
        let mut n = start;
        loop {
            let candidate = format!("{}{}{}", prefix, n, suffix);
            if !used.contains(&candidate) {
                return candidate;
            }
            n += 1;
        }
    }

    pub fn read_xml(&mut self, name: &str) -> Result<XmlElement, ZipStreamError> {
        if !self.patcher.has(name) {
            return Err(ZipStreamError::not_found(name));
        }
        let data = self.patcher.read_bytes(name, None, true)?;
        parse_xml_bytes(&data, name)
    }

    pub fn write_xml(&mut self, name: &str, root: &XmlElement, xml_declaration: bool) -> Result<bool, ZipStreamError> {
        let data = serialize_xml_bytes(root, xml_declaration);
        self.patcher.write_bytes(name, &data, METHOD_DEFLATED)
    }

    pub fn add_part(&mut self, name: &str, data: &[u8], content_type: Option<&str>) -> Result<bool, ZipStreamError> {
        validate_part_name(name)?;
        let changed = self.patcher.write_bytes(name, data, METHOD_DEFLATED)?;
        if let Some(ctype) = content_type {
            let mut ct = self.content_types()?;
            ct.ensure_override(&mut self.patcher, &format!("/{}", name.trim_start_matches('/')), ctype)?;
        }
        Ok(changed)
    }

    pub fn validate(&mut self) -> Value {
        let mut errors: Vec<String> = Vec::new();
        let mut warnings: Vec<String> = Vec::new();
        if !self.patcher.has(CT_NAME) {
            errors.push(format!("missing {}", CT_NAME));
        }
        let names = self.patcher.names(false);
        let mut lowered: BTreeMap<String, String> = BTreeMap::new();
        for name in &names {
            let low = name.to_lowercase();
            if let Some(previous) = lowered.get(&low) {
                if previous != name {
                    errors.push(format!("part names differ only by case: {:?} / {:?}", previous, name));
                }
            } else {
                lowered.insert(low, name.clone());
            }
            if let Err(err) = validate_part_name(name) {
                errors.push(format!("invalid part name {:?}: {}", name, err));
            }
        }
        let ct = if self.patcher.has(CT_NAME) {
            match self.content_types() {
                Ok(ct) => Some(ct),
                Err(err) => {
                    errors.push(format!("{}: {}", CT_NAME, err));
                    None
                }
            }
        } else {
            None
        };
        for name in &names {
            if name == CT_NAME {
                continue;
            }
            if name.ends_with(".xml") || name.ends_with(".rels") {
                match self.patcher.read_bytes(name, None, true).and_then(|data| parse_xml_bytes(&data, name)) {
                    Ok(_) => {}
                    Err(err) => errors.push(format!("{}: {}", name, err)),
                }
            }
            if name.ends_with(".rels") {
                let Some(source) = source_from_rels(name) else {
                    warnings.push(format!("unusual relationships part name: {}", name));
                    continue;
                };
                match Relationships::load(&mut self.patcher, &source) {
                    Ok(rels) => {
                        for item in rels.items() {
                            if item.target_mode.as_deref() == Some("External") {
                                continue;
                            }
                            let resolved = resolve_part_name(&source, &item.target);
                            if !self.patcher.has(&resolved) {
                                errors.push(format!(
                                    "{}: relationship {} -> {:?} points to missing part {:?}",
                                    name, item.id, item.target, resolved
                                ));
                            }
                        }
                    }
                    Err(err) => errors.push(format!("{}: {}", name, err)),
                }
                continue;
            }
            if let Some(ct) = &ct {
                if ct.content_type(name).is_none() {
                    errors.push(format!("no content type for part /{}", name));
                }
            }
        }
        json!({"errors": errors, "warnings": warnings})
    }
}
