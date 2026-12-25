//! Byte-level carriers for the equation payload.
//!
//! The complete payload travels inside the picture (PNG text chunk, SVG
//! metadata), inside the embedded OLE stream and in the package's
//! `customXml` store.  This module implements the store XML, its item
//! properties, and generic payload discovery for opaque carriers such as
//! compound files.  The picture codecs live with the picture pipeline.

use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use quick_xml::events::Event;
use quick_xml::Reader;
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};

use crate::canonical::{canonical_json, sha256_hex};
use crate::constants as C;
use crate::model::EquationObject;
use crate::report::{Issue, Severity};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PayloadError(pub String);

impl std::fmt::Display for PayloadError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for PayloadError {}

fn perr<T>(message: impl Into<String>) -> Result<T, PayloadError> {
    Err(PayloadError(message.into()))
}

// ===========================================================================
// Minimal XML DOM
// ===========================================================================

#[derive(Debug, Clone)]
struct XmlNode {
    ns: Option<String>,
    local: String,
    attrs: Vec<(Option<String>, String, String)>,
    text: String,
    children: Vec<XmlNode>,
}

impl XmlNode {
    fn attr(&self, local: &str) -> Option<&str> {
        self.attrs.iter()
            .find(|(_, name, _)| name == local)
            .map(|(_, _, value)| value.as_str())
    }

    fn child(&self, local: &str) -> Option<&XmlNode> {
        self.children.iter().find(|c| c.local == local)
    }
}

fn split_qname(name: &str) -> (Option<&str>, &str) {
    match name.split_once(':') {
        Some((prefix, local)) => (Some(prefix), local),
        None => (None, name),
    }
}

fn resolve_ns(prefix: Option<&str>, mappings: &[(String, String)]) -> Option<String> {
    let key = prefix.unwrap_or("");
    for (p, uri) in mappings.iter().rev() {
        if p == key {
            return if uri.is_empty() { None } else { Some(uri.clone()) };
        }
    }
    if prefix.is_none() {
        return None;
    }
    // Unbound prefixes stay unresolved (None) rather than failing the parse.
    None
}

fn parse_xml_dom_inner(xml: &str) -> Result<XmlNode, PayloadError> {
    let mut reader = Reader::from_str(xml);
    reader.config_mut().trim_text(false);
    let mut stack: Vec<(XmlNode, Vec<(String, String)>)> = Vec::new();
    let mut root: Option<XmlNode> = None;
    // Keep already finished nodes in parent order; `stack` holds open nodes.
    let base_ns: Vec<(String, String)> = vec![
        ("xml".to_string(), "http://www.w3.org/XML/1998/namespace".to_string()),
    ];
    let mut pending_children: Vec<Vec<XmlNode>> = Vec::new();
    loop {
        let event = match reader.read_event() {
            Ok(event) => event,
            Err(exc) => return perr(format!("not well-formed XML: {exc}")),
        };
        match event {
            Event::Start(start) => {
                let parent_ns: Vec<(String, String)> = stack.last()
                    .map(|(_, ns)| ns.clone())
                    .unwrap_or_else(|| base_ns.clone());
                let (node, mappings) = build_node(&start, &parent_ns)?;
                stack.push((node, mappings));
                pending_children.push(Vec::new());
            }
            Event::Empty(start) => {
                let parent_ns: Vec<(String, String)> = stack.last()
                    .map(|(_, ns)| ns.clone())
                    .unwrap_or_else(|| base_ns.clone());
                let (node, _) = build_node(&start, &parent_ns)?;
                if let Some(children) = pending_children.last_mut() {
                    children.push(node);
                } else {
                    root = Some(node);
                }
            }
            Event::End(_) => {
                let Some((mut node, _)) = stack.pop() else {
                    return perr("not well-formed XML: unexpected closing tag");
                };
                if let Some(children) = pending_children.pop() {
                    node.children = children;
                }
                if let Some(children) = pending_children.last_mut() {
                    children.push(node);
                } else if root.is_none() {
                    root = Some(node);
                } else {
                    return perr("not well-formed XML: multiple root elements");
                }
            }
            Event::Text(text) => {
                if let Some((node, _)) = stack.last_mut() {
                    let raw = text.unescape().map_err(|exc| PayloadError(format!("not well-formed XML: {exc}")))?;
                    node.text.push_str(&raw);
                } else if !text.into_inner().iter().all(|b| b.is_ascii_whitespace()) {
                    return perr("not well-formed XML: text outside the root element");
                }
            }
            Event::CData(data) => {
                if let Some((node, _)) = stack.last_mut() {
                    node.text.push_str(&String::from_utf8_lossy(&data.into_inner()));
                }
            }
            Event::Eof => break,
            _ => {}
        }
    }
    if !stack.is_empty() {
        return perr("not well-formed XML: unclosed element");
    }
    root.ok_or_else(|| PayloadError("XML document has no root element".to_string()))
}

fn build_node(start: &quick_xml::events::BytesStart<'_>, parent_ns: &[(String, String)])
              -> Result<(XmlNode, Vec<(String, String)>), PayloadError> {
    let mut mappings = parent_ns.to_vec();
    let mut raw_attrs: Vec<(String, String)> = Vec::new();
    for attr in start.attributes() {
        let attr = attr.map_err(|exc| PayloadError(format!("not well-formed XML: {exc}")))?;
        let key = String::from_utf8_lossy(attr.key.as_ref()).to_string();
        let value = attr.unescape_value()
            .map_err(|exc| PayloadError(format!("not well-formed XML: {exc}")))?
            .to_string();
        raw_attrs.push((key, value));
    }
    for (key, value) in &raw_attrs {
        if key == "xmlns" {
            mappings.push((String::new(), value.clone()));
        } else if let Some(prefix) = key.strip_prefix("xmlns:") {
            mappings.push((prefix.to_string(), value.clone()));
        }
    }
    let name = String::from_utf8_lossy(start.name().as_ref()).to_string();
    let (prefix, local) = split_qname(&name);
    let mut attrs = Vec::new();
    for (key, value) in &raw_attrs {
        if key == "xmlns" || key.starts_with("xmlns:") {
            continue;
        }
        let (aprefix, alocal) = split_qname(key);
        attrs.push((resolve_ns(aprefix, &mappings), alocal.to_string(), value.clone()));
    }
    let node = XmlNode {
        ns: resolve_ns(prefix, &mappings),
        local: local.to_string(),
        attrs,
        text: String::new(),
        children: Vec::new(),
    };
    Ok((node, mappings))
}

// ===========================================================================
// customXml store
// ===========================================================================

fn cdata(text: &str) -> String {
    format!("<![CDATA[{}]]>", text.replace("]]>", "]]]]><![CDATA[>"))
}

fn xml_decl() -> &'static str {
    "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n"
}

fn xml_attr(value: &str) -> String {
    value.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
        .replace('"', "&quot;")
}

fn value_to_attr_string(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => "None".to_string(),
        Some(Value::String(s)) => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        Some(Value::Bool(b)) => if *b { "True" } else { "False" }.to_string(),
        Some(other) => other.to_string(),
    }
}

/// Serialise a `<feq:equations>` store with one record per equation.
pub fn build_store_xml(equations: &[Value], config: Option<&Value>, generator: &str)
                       -> Result<String, String> {
    let mut payloads: Vec<Value> = equations.to_vec();
    payloads.sort_by(|a, b| {
        let ka = a.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let kb = b.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        ka.cmp(&kb)
    });
    let mut lines: Vec<String> = Vec::new();
    lines.push(xml_decl().trim_end_matches('\n').to_string());
    lines.push(format!(
        "<feq:equations xmlns:feq=\"{}\" version=\"{}\" generator=\"{}\">",
        C::FEO_NS, C::PAYLOAD_VERSION, xml_attr(generator)));
    if let Some(config) = config.filter(|c| !c.is_null()) {
        let text = canonical_json(config).map_err(|e| e.to_string())?;
        lines.push(format!("  <feq:config>{}</feq:config>", cdata(&text)));
    }
    for payload in &payloads {
        let text = canonical_json(payload).map_err(|e| e.to_string())?;
        let mut attrs = vec![
            format!("id=\"{}\"", xml_attr(&value_to_attr_string(payload.get("id")))),
            format!("rev=\"{}\"", xml_attr(&value_to_attr_string(payload.get("rev")))),
            format!("kind=\"{}\"", xml_attr(&value_to_attr_string(payload.get("kind")))),
            format!("source=\"{}\"", xml_attr(&value_to_attr_string(payload.get("source")))),
        ];
        if let Some(hash) = payload.get("hashes").and_then(Value::as_object)
            .and_then(|h| h.get("payload")).and_then(Value::as_str)
        {
            if !hash.is_empty() {
                attrs.push(format!("hash=\"{}\"", xml_attr(hash)));
            }
        }
        lines.push(format!("  <feq:equation {}>", attrs.join(" ")));
        lines.push(format!("    <feq:payload>{}</feq:payload>", cdata(&text)));
        lines.push("  </feq:equation>".to_string());
    }
    lines.push("</feq:equations>".to_string());
    Ok(lines.join("\n") + "\n")
}

#[derive(Debug, Clone, PartialEq)]
pub struct StoreData {
    pub equations: Vec<Value>,
    pub config: Value,
    pub version: Option<i64>,
    pub generator: Option<String>,
    pub legacy: bool,
    pub issues: Vec<Issue>,
}

impl Default for StoreData {
    fn default() -> Self {
        StoreData {
            equations: Vec::new(),
            config: Value::Object(Map::new()),
            version: None,
            generator: None,
            legacy: false,
            issues: Vec::new(),
        }
    }
}

fn loads_or_none(text: Option<&str>) -> Option<Value> {
    let text = text?.trim();
    if text.is_empty() {
        return None;
    }
    serde_json::from_str::<Value>(text).ok()
}

/// Parse a canonical store, or upgrade the 0.2 `meq` store on read.
pub fn parse_store_xml(xml: &str) -> Result<StoreData, PayloadError> {
    let root = parse_xml_dom_inner(xml)
        .map_err(|e| PayloadError(format!("customXml store is not well-formed XML: {}", e.0)))?;
    let ns = root.ns.clone().unwrap_or_default();
    if root.local != "equations" {
        return perr("customXml store root is not <equations>");
    }
    let mut out = StoreData::default();
    out.generator = root.attr("generator").map(|s| s.to_string());
    out.version = root.attr("version").and_then(|v| v.parse::<i64>().ok());
    if ns == C::LEGACY_MEQ_NS {
        out.legacy = true;
        return parse_legacy_store(&root, out);
    }
    if ns != C::FEO_NS {
        return perr(format!("unexpected customXml namespace {ns:?}"));
    }
    for child in &root.children {
        match child.local.as_str() {
            "config" => {
                if let Some(cfg) = loads_or_none(Some(&child.text)) {
                    if cfg.is_object() {
                        out.config = cfg;
                    }
                }
            }
            "equation" => {
                let id = child.attr("id").unwrap_or("").to_string();
                let payload_el = child.child("payload");
                let Some(payload_el) = payload_el else {
                    out.issues.push(Issue::new("store.payload_missing",
                        "equation record has no payload element", id, Severity::Error));
                    continue;
                };
                if payload_el.text.trim().is_empty() {
                    out.issues.push(Issue::new("store.payload_missing",
                        "equation record has no payload element", id, Severity::Error));
                    continue;
                }
                let payload: Value = match serde_json::from_str(&payload_el.text) {
                    Ok(p) => p,
                    Err(exc) => {
                        out.issues.push(Issue::new("store.payload_invalid",
                            format!("payload is not valid JSON: {exc}"), id, Severity::Error));
                        continue;
                    }
                };
                let Some(map) = payload.as_object() else {
                    out.issues.push(Issue::new("store.payload_invalid",
                        "payload is not a JSON object", id, Severity::Error));
                    continue;
                };
                for (attr, key) in [("id", "id"), ("rev", "rev"), ("kind", "kind"), ("source", "source")] {
                    if let Some(value) = child.attr(attr) {
                        if value_to_attr_string(map.get(key)) != value {
                            out.issues.push(Issue::new("store.attribute_mismatch",
                                format!("record attribute {attr} disagrees with the payload"),
                                id.clone(), Severity::Error));
                        }
                    }
                }
                if let Some(hash_attr) = child.attr("hash") {
                    let stored_hash = map.get("hashes").and_then(Value::as_object)
                        .and_then(|h| h.get("payload")).and_then(Value::as_str);
                    if !hash_attr.is_empty() {
                        if let Some(stored_hash) = stored_hash {
                            if hash_attr != stored_hash {
                                out.issues.push(Issue::new("store.hash_mismatch",
                                    "record hash attribute disagrees with the payload hash",
                                    id.clone(), Severity::Error));
                            }
                        }
                    }
                }
                out.equations.push(payload);
            }
            _ => {}
        }
    }
    Ok(out)
}

fn parse_legacy_store(root: &XmlNode, mut out: StoreData) -> Result<StoreData, PayloadError> {
    for child in &root.children {
        if child.local == "config" {
            if let Some(cfg) = loads_or_none(Some(&child.text)) {
                if cfg.is_object() {
                    out.config = cfg;
                }
            }
            continue;
        }
        if child.local != "equation" {
            continue;
        }
        let eq_id = child.attr("id").unwrap_or("").to_string();
        let mut fields: Map<String, Value> = Map::new();
        for sub in &child.children {
            let text = sub.text.trim();
            let name = sub.local.as_str();
            if name == "hashes" {
                continue;
            }
            if ["ast", "style", "numbering", "anchor", "assets", "extra"].contains(&name) {
                if text.is_empty() {
                    fields.insert(name.to_string(), Value::Null);
                } else {
                    fields.insert(name.to_string(),
                                  loads_or_none(Some(text)).unwrap_or(Value::Null));
                }
            } else if name == "latex" {
                fields.insert("latex".to_string(), json!(text));
            }
        }
        let ast = fields.get("ast").cloned().unwrap_or(Value::Null);
        let ast_ok = ast.as_object().map(|m| !m.is_empty()).unwrap_or(false);
        if !ast_ok {
            out.issues.push(Issue::new("store.legacy_no_ast",
                "legacy record has no usable AST", eq_id, Severity::Warning));
            continue;
        }
        let source = match child.attr("source").unwrap_or("import") {
            "pptx" => "powerpoint",
            "word" => "word",
            "editor" => "editor",
            _ => "import",
        };
        let rev = child.attr("rev").and_then(|v| v.parse::<i64>().ok()).unwrap_or(1);
        let created = child.attr("created").unwrap_or("1970-01-01T00:00:00Z").to_string();
        let updated = child.attr("updated").map(|s| s.to_string())
            .or_else(|| child.attr("created").map(|s| s.to_string()))
            .unwrap_or_else(|| "1970-01-01T00:00:00Z".to_string());
        let object_of = |value: Option<&Value>| -> Map<String, Value> {
            match value {
                Some(Value::Object(map)) => map.clone(),
                _ => Map::new(),
            }
        };
        let mut obj = EquationObject {
            id: eq_id.clone(),
            rev,
            kind: child.attr("kind").unwrap_or("display").to_string(),
            source: source.to_string(),
            ast,
            latex: fields.get("latex").filter(|v| !v.is_null()).cloned(),
            style: object_of(fields.get("style")),
            numbering: fields.get("numbering").filter(|v| !v.is_null()).cloned(),
            render: Map::new(),
            metadata: Map::new(),
            created,
            updated,
            assets: object_of(fields.get("assets")),
            extra: object_of(fields.get("extra")),
            hashes: Default::default(),
            unknown: Map::new(),
        };
        if let Some(anchor) = fields.get("anchor") {
            let truthy = match anchor {
                Value::Null => false,
                Value::Object(m) => !m.is_empty(),
                Value::Array(a) => !a.is_empty(),
                Value::String(s) => !s.is_empty(),
                Value::Bool(b) => *b,
                Value::Number(n) => n.as_f64().map(|v| v != 0.0).unwrap_or(true),
            };
            if truthy {
                obj.extra.insert("legacyAnchor".to_string(), anchor.clone());
            }
        }
        let payload = obj.to_payload();
        let mut obj2 = EquationObject::from_payload(&payload).map_err(PayloadError)?;
        obj2.stamp().map_err(PayloadError)?;
        out.equations.push(obj2.to_payload());
        out.issues.push(Issue::new("store.legacy_record",
            "upgraded a 0.2 customXml record", eq_id, Severity::Info));
    }
    Ok(out)
}

fn random_uuid() -> String {
    static COUNTER: AtomicU64 = AtomicU64::new(0);
    let mut bytes = [0u8; 16];
    let mut block = 0u64;
    while block < 2 {
        let mut hasher = Sha256::new();
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos() as u64).unwrap_or(0);
        let count = COUNTER.fetch_add(1, Ordering::Relaxed);
        hasher.update(nanos.to_le_bytes());
        hasher.update(count.to_le_bytes());
        hasher.update(std::process::id().to_le_bytes());
        hasher.update(block.to_le_bytes());
        let digest = hasher.finalize();
        bytes[(block as usize * 8)..(block as usize * 8 + 8)].copy_from_slice(&digest[..8]);
        block += 1;
    }
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    format!(
        "{{{:02X}{:02X}{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}{:02X}{:02X}{:02X}{:02X}}}",
        bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5], bytes[6], bytes[7],
        bytes[8], bytes[9], bytes[10], bytes[11], bytes[12], bytes[13], bytes[14], bytes[15])
}

pub fn build_item_props_xml(item_id: Option<&str>, namespace: &str) -> String {
    let item = item_id.map(|s| s.to_string()).unwrap_or_else(random_uuid);
    format!(
        "{}<ds:datastoreItem xmlns:ds=\"{}\" ds:itemID=\"{}\"><ds:schemaRefs><ds:schemaRef ds:uri=\"{}\"/></ds:schemaRefs></ds:datastoreItem>\n",
        xml_decl(), C::DS, xml_attr(&item), xml_attr(namespace))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ItemProps {
    pub item_id: Option<String>,
    pub schemas: Vec<String>,
}

fn collect_schema_refs(node: &XmlNode, schemas: &mut Vec<String>) {
    if node.local == "schemaRef" {
        if let Some(uri) = node.attr("uri") {
            if !uri.is_empty() {
                schemas.push(uri.to_string());
            }
        }
    }
    for child in &node.children {
        collect_schema_refs(child, schemas);
    }
}

pub fn parse_item_props_xml(xml: &str) -> Result<ItemProps, PayloadError> {
    let root = parse_xml_dom_inner(xml)?;
    let mut schemas = Vec::new();
    collect_schema_refs(&root, &mut schemas);
    Ok(ItemProps { item_id: root.attr("itemID").map(|s| s.to_string()), schemas })
}

// ===========================================================================
// Generic JSON payload finder (OLE stream, unknown carriers)
// ===========================================================================

const FORMAT_MARKER: &[u8] = b"\"format\":\"formularly-equation\"";

fn json_object_start_before(raw: &[u8], pos: usize) -> Option<usize> {
    let mut depth: i64 = 0;
    let mut in_string = false;
    let mut i = pos as i64 - 1;
    while i >= 0 {
        let ch = raw[i as usize];
        if ch == 0x22 {
            let mut j = i - 1;
            let mut backslashes = 0;
            while j >= 0 && raw[j as usize] == 0x5C {
                backslashes += 1;
                j -= 1;
            }
            if backslashes % 2 == 0 {
                in_string = !in_string;
            }
        } else if !in_string {
            if ch == 0x7D {
                depth += 1;
            } else if ch == 0x7B {
                if depth == 0 {
                    return Some(i as usize);
                }
                depth -= 1;
            }
        }
        i -= 1;
    }
    None
}

fn decode_object_at(raw: &[u8], start: usize) -> Option<Value> {
    let text = String::from_utf8_lossy(&raw[start..]);
    let deserializer = serde_json::Deserializer::from_str(&text);
    let stream = deserializer.into_iter::<Value>();
    let first = stream.into_iter().next();
    let obj = match first {
        Some(Ok(value)) => Some(value),
        _ => {
            let end = text.find('}')?;
            serde_json::from_str::<Value>(&text[..=end]).ok()
        }
    }?;
    let map = obj.as_object()?;
    if map.get("format").and_then(Value::as_str) == Some(C::PAYLOAD_FORMAT)
        && map.contains_key("id") && map.contains_key("ast")
    {
        Some(obj)
    } else {
        None
    }
}

/// Find canonical payload objects stored as UTF-8 JSON inside `data`.
///
/// Used for the `Formularly Equation` OLE stream, whose bytes are exactly
/// the canonical payload, and as a last-resort reader for carriers produced
/// by other tools.
pub fn find_payload_blobs(data: &[u8], limit: usize) -> Vec<Value> {
    let mut found: Vec<Value> = Vec::new();
    let mut seen: Vec<String> = Vec::new();
    let mut start = 0usize;
    while start + FORMAT_MARKER.len() <= data.len() {
        let Some(rel) = find_subslice(&data[start..], FORMAT_MARKER) else {
            break;
        };
        let marker = start + rel;
        start = marker + 1;
        let mut obj = None;
        if let Some(brace) = json_object_start_before(data, marker) {
            obj = decode_object_at(data, brace);
        }
        if obj.is_none() {
            let mut candidates: Vec<usize> = Vec::new();
            let mut search_end = marker;
            while candidates.len() < limit {
                let Some(pos) = rfind_subslice(&data[..search_end], b"{\"") else { break };
                candidates.push(pos);
                search_end = pos;
            }
            for cand in candidates {
                if let Some(value) = decode_object_at(data, cand) {
                    obj = Some(value);
                    break;
                }
            }
        }
        if let Some(value) = obj {
            let key = canonical_json(&value).unwrap_or_default();
            if !seen.contains(&key) {
                seen.push(key);
                found.push(value);
            }
        }
    }
    found
}

fn find_subslice(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || haystack.len() < needle.len() {
        return None;
    }
    haystack.windows(needle.len()).position(|w| w == needle)
}

fn rfind_subslice(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || haystack.len() < needle.len() {
        return None;
    }
    haystack.windows(needle.len()).rposition(|w| w == needle)
}

/// Cheap check that an embedded-object blob names the Formularly ProgID.
pub fn blob_has_progid(data: &[u8]) -> bool {
    let ascii = C::PROGID.as_bytes();
    if find_subslice(data, ascii).is_some() {
        return true;
    }
    let mut utf16 = Vec::with_capacity(C::PROGID.len() * 2);
    for unit in C::PROGID.encode_utf16() {
        utf16.extend_from_slice(&unit.to_le_bytes());
    }
    find_subslice(data, &utf16).is_some()
}

/// Parse a payload-only JSON document (clipboard or sidecar files).
pub fn parse_payload_bytes(data: &[u8]) -> Result<Value, PayloadError> {
    let text = std::str::from_utf8(data)
        .map_err(|exc| PayloadError(format!("payload is not UTF-8 JSON: {exc}")))?;
    let value: Value = serde_json::from_str(text)
        .map_err(|exc| PayloadError(format!("payload is not UTF-8 JSON: {exc}")))?;
    if !value.is_object() {
        return perr("payload is not a JSON object");
    }
    Ok(value)
}

/// SHA-256 convenience for callers of the store module.
pub fn payload_sha256(data: &[u8]) -> String {
    sha256_hex(data)
}
