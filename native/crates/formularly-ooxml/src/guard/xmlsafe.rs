//! Bounded, entity-free XML parsing.
//!
//! The parser refuses DOCTYPE declarations, entity declarations, external
//! entities and processing instructions, enforces element/depth/attribute/text
//! limits while the document is read, and never resolves anything outside the
//! input bytes.  Namespaces are resolved to Clark notation (`{uri}local`).

use std::collections::{BTreeMap, HashMap};

use quick_xml::events::Event;
use quick_xml::Reader;

use super::errors::EqGuardError;
use super::limits::XMLLimits;

const ALLOWED_ENCODINGS: &[&str] = &[
    "utf-8",
    "utf8",
    "utf-16",
    "utf16",
    "utf-16le",
    "utf-16be",
    "utf-16-le",
    "utf-16-be",
    "utf16le",
    "utf16be",
    "us-ascii",
    "ascii",
];

const XML_NS: &str = "http://www.w3.org/XML/1998/namespace";

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct XmlStats {
    pub bytes_in: usize,
    pub elements: usize,
    pub max_depth: usize,
    pub attributes: usize,
    pub text_bytes: usize,
    pub comments: usize,
    pub comment_bytes: usize,
}

impl XmlStats {
    pub fn to_json(&self) -> serde_json::Value {
        serde_json::json!({
            "bytes": self.bytes_in,
            "elements": self.elements,
            "max_depth": self.max_depth,
            "attributes": self.attributes,
            "text_bytes": self.text_bytes,
            "comments": self.comments,
        })
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct XmlElement {
    pub tag: String,
    pub attrs: BTreeMap<String, String>,
    pub children: Vec<XmlElement>,
    pub text: String,
    pub tail: String,
}

impl XmlElement {
    pub fn local_name(&self) -> &str {
        local_name(&self.tag)
    }

    pub fn namespace(&self) -> &str {
        namespace_of(&self.tag)
    }

    /// Depth-first iterator over this element and its descendants.
    pub fn iter(&self) -> XmlIter<'_> {
        XmlIter { stack: vec![self] }
    }

    pub fn children_named(&self, name: &str) -> Vec<&XmlElement> {
        self.children.iter().filter(|c| local_name(&c.tag) == name).collect()
    }
}

pub struct XmlIter<'a> {
    stack: Vec<&'a XmlElement>,
}

impl<'a> Iterator for XmlIter<'a> {
    type Item = &'a XmlElement;

    fn next(&mut self) -> Option<Self::Item> {
        let node = self.stack.pop()?;
        for child in node.children.iter().rev() {
            self.stack.push(child);
        }
        Some(node)
    }
}

/// Local part of a Clark-notation or plain tag name.
pub fn local_name(tag: &str) -> &str {
    if let Some(rest) = tag.strip_prefix('{') {
        if let Some(index) = rest.find('}') {
            return &rest[index + 1..];
        }
    }
    tag
}

/// Namespace URI of a Clark-notation tag, or an empty string.
pub fn namespace_of(tag: &str) -> &str {
    if let Some(rest) = tag.strip_prefix('{') {
        if let Some(index) = rest.find('}') {
            return &rest[..index];
        }
    }
    ""
}

fn decode_utf16(bytes: &[u8], big_endian: bool) -> Result<String, EqGuardError> {
    if bytes.len() % 2 != 0 {
        return Err(EqGuardError::xml("xml.malformed", "odd number of UTF-16 bytes"));
    }
    let mut units = Vec::with_capacity(bytes.len() / 2);
    for pair in bytes.chunks_exact(2) {
        units.push(if big_endian {
            u16::from_be_bytes([pair[0], pair[1]])
        } else {
            u16::from_le_bytes([pair[0], pair[1]])
        });
    }
    String::from_utf16(&units).map_err(|_| EqGuardError::xml("xml.malformed", "invalid UTF-16 text"))
}

fn input_to_text(data: &[u8]) -> Result<String, EqGuardError> {
    if data.starts_with(&[0xff, 0xfe]) {
        return decode_utf16(&data[2..], false);
    }
    if data.starts_with(&[0xfe, 0xff]) {
        return decode_utf16(&data[2..], true);
    }
    let body = data.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(data);
    std::str::from_utf8(body)
        .map(|s| s.to_string())
        .map_err(|_| EqGuardError::xml("xml.malformed", "XML input is not valid UTF-8"))
}

struct NamespaceScope {
    bindings: HashMap<String, String>,
}

impl NamespaceScope {
    fn root() -> Self {
        let mut bindings = HashMap::new();
        bindings.insert("xml".to_string(), XML_NS.to_string());
        Self { bindings }
    }

    fn child(&self) -> Self {
        Self { bindings: self.bindings.clone() }
    }
}

fn split_qname(name: &str) -> (&str, Option<&str>) {
    match name.find(':') {
        Some(index) => (&name[index + 1..], Some(&name[..index])),
        None => (name, None),
    }
}

fn resolve_element_name(name: &str, scope: &NamespaceScope) -> Result<String, EqGuardError> {
    let (local, prefix) = split_qname(name);
    match prefix {
        Some(prefix) => {
            if local.is_empty() || prefix.is_empty() {
                return Err(EqGuardError::xml("xml.malformed", "malformed qualified name"));
            }
            let uri = scope.bindings.get(prefix).ok_or_else(|| {
                EqGuardError::xml("xml.malformed", format!("unbound namespace prefix '{}'", prefix))
            })?;
            Ok(format!("{{{}}}{}", uri, local))
        }
        None => match scope.bindings.get("") {
            Some(uri) if !uri.is_empty() => Ok(format!("{{{}}}{}", uri, name)),
            _ => Ok(name.to_string()),
        },
    }
}

fn resolve_attribute_name(name: &str, scope: &NamespaceScope) -> Result<String, EqGuardError> {
    let (local, prefix) = split_qname(name);
    match prefix {
        Some(prefix) => {
            let uri = scope.bindings.get(prefix).ok_or_else(|| {
                EqGuardError::xml("xml.malformed", format!("unbound namespace prefix '{}'", prefix))
            })?;
            Ok(format!("{{{}}}{}", uri, local))
        }
        None => Ok(name.to_string()),
    }
}

/// Internal representation: an element is pushed on the stack, and moved into
/// its parent when it closes.
struct TreeBuilder {
    stack: Vec<XmlElement>,
    root: Option<XmlElement>,
}

impl TreeBuilder {
    fn new() -> Self {
        Self { stack: Vec::new(), root: None }
    }

    fn start(&mut self, tag: &str, attrs: BTreeMap<String, String>) {
        self.stack.push(XmlElement { tag: tag.to_string(), attrs, ..Default::default() });
    }

    fn end(&mut self, _tag: &str) {
        if let Some(node) = self.stack.pop() {
            if let Some(parent) = self.stack.last_mut() {
                parent.children.push(node);
            } else {
                self.root = Some(node);
            }
        }
    }

    fn data(&mut self, text: &str) {
        if let Some(top) = self.stack.last_mut() {
            if let Some(last_child) = top.children.last_mut() {
                last_child.tail.push_str(text);
            } else {
                top.text.push_str(text);
            }
        }
    }
}

struct Parser<'l, 'c> {
    limits: &'l XMLLimits,
    stats: XmlStats,
    depth: usize,
    scopes: Vec<NamespaceScope>,
    tag_stack: Vec<String>,
    pending_text: String,
    pending_chars: usize,
    builder: Option<TreeBuilder>,
    root_closed: bool,
    saw_root: bool,
    start_cb: Option<&'c mut dyn FnMut(&str, &BTreeMap<String, String>)>,
    end_cb: Option<&'c mut dyn FnMut(&str)>,
    text_cb: Option<&'c mut dyn FnMut(&str)>,
}

impl<'l, 'c> Parser<'l, 'c> {
    fn new(
        limits: &'l XMLLimits,
        build: bool,
        start_cb: Option<&'c mut dyn FnMut(&str, &BTreeMap<String, String>)>,
        end_cb: Option<&'c mut dyn FnMut(&str)>,
        text_cb: Option<&'c mut dyn FnMut(&str)>,
    ) -> Self {
        Self {
            limits,
            stats: XmlStats::default(),
            depth: 0,
            scopes: Vec::new(),
            tag_stack: Vec::new(),
            pending_text: String::new(),
            pending_chars: 0,
            builder: if build { Some(TreeBuilder::new()) } else { None },
            root_closed: false,
            saw_root: false,
            start_cb,
            end_cb,
            text_cb,
        }
    }

    fn flush_text(&mut self) -> Result<(), EqGuardError> {
        if self.pending_chars == 0 {
            self.pending_text.clear();
            return Ok(());
        }
        let chunk = std::mem::take(&mut self.pending_text);
        let size = self.pending_chars;
        self.pending_chars = 0;
        if size > self.limits.max_text_chunk {
            return Err(EqGuardError::xml("xml.text_too_large", "text node exceeds limit"));
        }
        self.stats.text_bytes += size;
        if self.stats.text_bytes > self.limits.max_total_text {
            return Err(EqGuardError::xml("xml.text_too_large", "total text exceeds limit"));
        }
        if self.depth == 0 && !chunk.chars().all(|c| c.is_whitespace()) {
            return Err(EqGuardError::xml("xml.malformed", "text outside the document element"));
        }
        if let Some(builder) = self.builder.as_mut() {
            builder.data(&chunk);
        }
        if let Some(cb) = self.text_cb.as_mut() {
            cb(&chunk);
        }
        Ok(())
    }

    fn push_text(&mut self, text: &str) {
        self.pending_chars += text.chars().count();
        self.pending_text.push_str(text);
    }

    fn start(&mut self, raw_name: &str, raw_attrs: Vec<(String, String)>) -> Result<(), EqGuardError> {
        self.flush_text()?;
        let lim = self.limits;
        if self.root_closed {
            return Err(EqGuardError::xml("xml.malformed", "more than one document element"));
        }
        if self.depth == 0 {
            self.saw_root = true;
        }
        self.depth += 1;
        self.stats.elements += 1;
        if self.depth > lim.max_depth {
            return Err(EqGuardError::xml("xml.too_deep", format!("nesting deeper than {}", lim.max_depth)));
        }
        if self.stats.elements > lim.max_elements {
            return Err(EqGuardError::xml(
                "xml.too_many_elements",
                format!("more than {} elements", lim.max_elements),
            ));
        }
        if self.depth > self.stats.max_depth {
            self.stats.max_depth = self.depth;
        }
        let mut scope = self.scopes.last().map(|s| s.child()).unwrap_or_else(NamespaceScope::root);
        for (name, value) in &raw_attrs {
            if name == "xmlns" {
                scope.bindings.insert(String::new(), value.clone());
            } else if let Some(prefix) = name.strip_prefix("xmlns:") {
                if prefix.is_empty() || prefix.contains(':') || prefix == "xmlns" {
                    return Err(EqGuardError::xml("xml.malformed", "invalid namespace declaration"));
                }
                scope.bindings.insert(prefix.to_string(), value.clone());
            }
        }
        let tag = resolve_element_name(raw_name, &scope)?;
        let mut attrs: BTreeMap<String, String> = BTreeMap::new();
        let mut count = 0usize;
        for (name, value) in &raw_attrs {
            if name == "xmlns" || name.starts_with("xmlns:") {
                continue;
            }
            count += 1;
            let resolved = resolve_attribute_name(name, &scope)?;
            if resolved.chars().count() > lim.max_attribute_length
                || name.chars().count() > lim.max_attribute_length
            {
                return Err(EqGuardError::xml("xml.attribute_too_long", "attribute name exceeds limit"));
            }
            if value.chars().count() > lim.max_attribute_length {
                return Err(EqGuardError::xml("xml.attribute_too_long", "attribute value exceeds limit"));
            }
            attrs.insert(resolved, value.clone());
        }
        if count > lim.max_attributes_per_element {
            return Err(EqGuardError::xml(
                "xml.too_many_attributes",
                format!("more than {} attributes", lim.max_attributes_per_element),
            ));
        }
        self.stats.attributes += count;
        self.scopes.push(scope);
        self.tag_stack.push(tag.clone());
        if let Some(cb) = self.start_cb.as_mut() {
            cb(&tag, &attrs);
        }
        if let Some(builder) = self.builder.as_mut() {
            builder.start(&tag, attrs);
        }
        Ok(())
    }

    fn end(&mut self, raw_name: &str) -> Result<(), EqGuardError> {
        self.flush_text()?;
        if self.tag_stack.is_empty() {
            return Err(EqGuardError::xml("xml.malformed", "unexpected closing tag"));
        }
        // quick-xml already verified the closing name matches the opening one.
        let _ = raw_name;
        let resolved = self.tag_stack.pop().unwrap_or_default();
        self.scopes.pop();
        if let Some(cb) = self.end_cb.as_mut() {
            cb(&resolved);
        }
        if let Some(builder) = self.builder.as_mut() {
            builder.end(&resolved);
        }
        self.depth = self.depth.saturating_sub(1);
        if self.depth == 0 {
            self.root_closed = true;
        }
        Ok(())
    }
}

fn parse_raw_attrs(
    e: &quick_xml::events::BytesStart<'_>,
) -> Result<Vec<(String, String)>, EqGuardError> {
    let mut out = Vec::new();
    let attrs = e.attributes();
    for attr in attrs {
        let attr = attr.map_err(|err| EqGuardError::xml("xml.malformed", err.to_string()))?;
        let key = std::str::from_utf8(attr.key.as_ref())
            .map_err(|_| EqGuardError::xml("xml.malformed", "attribute name is not UTF-8"))?
            .to_string();
        let value = attr
            .unescape_value()
            .map_err(|err| EqGuardError::xml("xml.malformed", err.to_string()))?
            .into_owned();
        out.push((key, value));
    }
    Ok(out)
}

fn run<'l, 'c>(
    data: &[u8],
    limits: &'l XMLLimits,
    build: bool,
    start_cb: Option<&'c mut dyn FnMut(&str, &BTreeMap<String, String>)>,
    end_cb: Option<&'c mut dyn FnMut(&str)>,
    text_cb: Option<&'c mut dyn FnMut(&str)>,
) -> Result<(XmlStats, Option<XmlElement>), EqGuardError> {
    if data.len() > limits.max_bytes {
        return Err(EqGuardError::xml(
            "xml.too_large",
            format!("XML part exceeds {} bytes", limits.max_bytes),
        ));
    }
    let text = input_to_text(data)?;
    let mut reader = Reader::from_str(&text);
    {
        let config = reader.config_mut();
        config.check_end_names = true;
        config.check_comments = true;
        config.trim_text(false);
        config.expand_empty_elements = false;
    }
    let mut parser = Parser::new(limits, build, start_cb, end_cb, text_cb);
    parser.stats.bytes_in = data.len();
    loop {
        let event = reader
            .read_event()
            .map_err(|err| EqGuardError::xml("xml.malformed", err.to_string()))?;
        match event {
            Event::Start(e) => {
                let name = String::from_utf8_lossy(e.name().as_ref()).into_owned();
                let attrs = parse_raw_attrs(&e)?;
                parser.start(&name, attrs)?;
            }
            Event::Empty(e) => {
                let name = String::from_utf8_lossy(e.name().as_ref()).into_owned();
                let attrs = parse_raw_attrs(&e)?;
                parser.start(&name, attrs)?;
                parser.end(&name)?;
            }
            Event::End(e) => {
                let name = String::from_utf8_lossy(e.name().as_ref()).into_owned();
                parser.end(&name)?;
            }
            Event::Text(e) => {
                let value = e
                    .unescape()
                    .map_err(|err| EqGuardError::xml("xml.malformed", err.to_string()))?;
                parser.push_text(&value);
            }
            Event::CData(e) => {
                let raw = e.into_inner();
                let value = std::str::from_utf8(&raw)
                    .map_err(|_| EqGuardError::xml("xml.malformed", "CDATA is not UTF-8"))?
                    .to_string();
                parser.push_text(&value);
            }
            Event::Comment(e) => {
                parser.flush_text()?;
                let value = std::str::from_utf8(e.as_ref())
                    .map_err(|_| EqGuardError::xml("xml.malformed", "comment is not UTF-8"))?;
                parser.stats.comments += 1;
                parser.stats.comment_bytes += value.chars().count();
                if parser.stats.comments > limits.max_comments {
                    return Err(EqGuardError::xml("xml.too_many_comments", "too many comments"));
                }
                if parser.stats.comment_bytes > limits.max_comment_bytes {
                    return Err(EqGuardError::xml("xml.comment_too_large", "comment exceeds limit"));
                }
            }
            Event::Decl(e) => {
                let version = e
                    .version()
                    .map_err(|err| EqGuardError::xml("xml.malformed", err.to_string()))?;
                let version = String::from_utf8_lossy(&version).into_owned();
                if version != "1.0" {
                    return Err(EqGuardError::xml(
                        "xml.version",
                        format!("XML version '{}' is not accepted", version),
                    ));
                }
                if let Some(enc) = e.encoding() {
                    let enc = enc.map_err(|err| EqGuardError::xml("xml.malformed", err.to_string()))?;
                    let enc = String::from_utf8_lossy(&enc).trim().to_lowercase();
                    if !ALLOWED_ENCODINGS.contains(&enc.as_str()) {
                        return Err(EqGuardError::xml(
                            "xml.encoding",
                            format!("encoding '{}' is not accepted", enc),
                        ));
                    }
                }
            }
            Event::PI(_) => {
                return Err(EqGuardError::xml(
                    "xml.processing_instruction",
                    "processing instructions are not accepted",
                ));
            }
            Event::DocType(_) => {
                return Err(EqGuardError::xml("xml.doctype", "DOCTYPE declarations are not accepted"));
            }
            Event::Eof => break,
        }
    }
    parser.flush_text()?;
    if parser.depth != 0 {
        return Err(EqGuardError::xml("xml.malformed", "unclosed element"));
    }
    if !parser.saw_root {
        return Err(EqGuardError::xml("xml.malformed", "no document element"));
    }
    let root = parser.builder.and_then(|b| b.root);
    if build && root.is_none() {
        return Err(EqGuardError::xml("xml.malformed", "no document element"));
    }
    Ok((parser.stats, root))
}

/// Parse bounded XML bytes into a tree.
pub fn parse_xml(data: &[u8], limits: Option<&XMLLimits>) -> Result<XmlElement, EqGuardError> {
    let default = XMLLimits::default();
    let lim = limits.unwrap_or(&default);
    let (_, root) = run(data, lim, true, None, None, None)?;
    root.ok_or_else(|| EqGuardError::xml("xml.malformed", "no document element"))
}

/// Stream XML element events under the same limits as [`parse_xml`].
pub fn walk_xml<'c>(
    data: &[u8],
    limits: Option<&XMLLimits>,
    start: Option<&'c mut dyn FnMut(&str, &BTreeMap<String, String>)>,
    end: Option<&'c mut dyn FnMut(&str)>,
    text: Option<&'c mut dyn FnMut(&str)>,
) -> Result<XmlStats, EqGuardError> {
    let default = XMLLimits::default();
    let lim = limits.unwrap_or(&default);
    let (stats, _) = run(data, lim, false, start, end, text)?;
    Ok(stats)
}

/// Validate XML bytes without keeping a tree.
pub fn check_xml(data: &[u8], limits: Option<&XMLLimits>) -> Result<XmlStats, EqGuardError> {
    walk_xml(data, limits, None, None, None)
}

#[cfg(test)]
mod tests {
    use super::*;

    const W: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";

    #[test]
    fn parse_namespaces_attributes_text_tail() {
        let data = format!(
            r#"<w:document xmlns:w="{}" w:rsid="1" xml:space="preserve"><w:body><w:p><w:r><w:t>one</w:t></w:r><w:r><w:t>two</w:t></w:r></w:p><w:p/></w:body></w:document>"#,
            W
        );
        let root = parse_xml(data.as_bytes(), None).unwrap();
        assert_eq!(root.tag, format!("{{{}}}document", W));
        assert_eq!(local_name(&root.tag), "document");
        assert_eq!(namespace_of(&root.tag), W);
        assert_eq!(root.attrs[&format!("{{{}}}rsid", W)], "1");
        assert_eq!(root.attrs["{http://www.w3.org/XML/1998/namespace}space"], "preserve");
        let body = &root.children[0];
        assert_eq!(body.children.len(), 2);
        let texts: Vec<&str> = root
            .iter()
            .filter(|el| local_name(&el.tag) == "t")
            .map(|el| el.text.as_str())
            .collect();
        assert_eq!(texts, vec!["one", "two"]);
    }

    #[test]
    fn cdata_comments_and_entities() {
        let data = b"<a><!-- note --><b><![CDATA[<x> & y]]></b><c>a &amp; b &#65;</c></a>";
        let root = parse_xml(data, None).unwrap();
        assert_eq!(root.children[0].text, "<x> & y");
        assert_eq!(root.children[1].text, "a & b A");
        let stats = check_xml(data, None).unwrap();
        assert_eq!(stats.elements, 3);
        assert_eq!(stats.comments, 1);
    }

    #[test]
    fn text_input_is_accepted() {
        let root = parse_xml("<a>hé</a>".as_bytes(), None).unwrap();
        assert_eq!(root.text, "hé");
    }

    #[test]
    fn malformed_documents() {
        for data in [
            "<a><b></a>".as_bytes(),
            b"not xml",
            b"<a",
            b"<a>&unknown;</a>",
            b"<p:a xmlns:p=\"urn:x\"><q:b/></p:a>",
            b"",
            b"<a/><b/>",
        ] {
            let err = parse_xml(data, None).unwrap_err();
            assert_eq!(err.code, "xml.malformed", "{:?}", String::from_utf8_lossy(data));
        }
    }

    #[test]
    fn doctype_is_refused() {
        let docs: &[&[u8]] = &[
            b"<!DOCTYPE x><x/>",
            b"<!DOCTYPE x [<!ENTITY a \"boom\">]><x>&a;</x>",
            b"<!DOCTYPE x SYSTEM \"http://example.invalid/x.dtd\"><x/>",
            b"<!DOCTYPE x [<!ENTITY % p SYSTEM \"file:///etc/passwd\"> %p;]><x/>",
            b"<!DOCTYPE x [<!ELEMENT x ANY>]><x/>",
            b"<!DOCTYPE x [<!ATTLIST x a CDATA #IMPLIED>]><x/>",
        ];
        for data in docs {
            let err = parse_xml(data, None).unwrap_err();
            assert_eq!(err.code, "xml.doctype", "{:?}", String::from_utf8_lossy(data));
        }
    }

    #[test]
    fn processing_instructions_are_refused() {
        for data in [
            b"<?xml-stylesheet href=\"http://x/y.css\"?><a/>".as_slice(),
            b"<a><?pi data?></a>".as_slice(),
        ] {
            let err = parse_xml(data, None).unwrap_err();
            assert_eq!(err.code, "xml.processing_instruction");
        }
    }

    #[test]
    fn bad_version_or_encoding_declaration() {
        let err = parse_xml(b"<?xml version=\"1.1\"?><a/>", None).unwrap_err();
        assert_eq!(err.code, "xml.version");
        let err = parse_xml(b"<?xml version=\"1.0\" encoding=\"windows-1252\"?><a/>", None).unwrap_err();
        assert_eq!(err.code, "xml.encoding");
        assert!(parse_xml(b"<?xml version=\"1.0\" encoding=\"UTF-8\"?><a/>", None).is_ok());
    }

    #[test]
    fn size_depth_element_attribute_limits() {
        let big = format!("<a>{}</a>", "x".repeat(100));
        let err = parse_xml(big.as_bytes(), Some(&XMLLimits { max_bytes: 50, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "xml.too_large");
        let err = parse_xml(b"<a><b><c/></b></a>", Some(&XMLLimits { max_depth: 2, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "xml.too_deep");
        let err = parse_xml(b"<a><b/><c/></a>", Some(&XMLLimits { max_elements: 2, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "xml.too_many_elements");
        let err = parse_xml(b"<a x=\"1\" y=\"2\" z=\"3\"/>", Some(&XMLLimits { max_attributes_per_element: 2, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "xml.too_many_attributes");
        let data = format!("<a x=\"{}\"/>", "v".repeat(100));
        let err = parse_xml(data.as_bytes(), Some(&XMLLimits { max_attribute_length: 20, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "xml.attribute_too_long");
    }

    #[test]
    fn text_and_comment_limits() {
        let data = format!("<a>{}</a>", "x".repeat(100));
        let err = parse_xml(data.as_bytes(), Some(&XMLLimits { max_text_chunk: 20, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "xml.text_too_large");
        let err = parse_xml(
            format!("<a>{0}<b>{0}</b></a>", "x".repeat(30)).as_bytes(),
            Some(&XMLLimits { max_text_chunk: 64, max_total_text: 40, ..Default::default() }),
        )
        .unwrap_err();
        assert_eq!(err.code, "xml.text_too_large");
        let data = format!("<!--{}--><a/>", "c".repeat(100));
        let err = parse_xml(data.as_bytes(), Some(&XMLLimits { max_comment_bytes: 20, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "xml.comment_too_large");
        let err = parse_xml(b"<!--a--><!--b--><a/>", Some(&XMLLimits { max_comments: 1, ..Default::default() })).unwrap_err();
        assert_eq!(err.code, "xml.too_many_comments");
    }

    #[test]
    fn walk_events_and_stats() {
        let events: std::cell::RefCell<Vec<String>> = std::cell::RefCell::new(Vec::new());
        let mut start = |tag: &str, attrs: &BTreeMap<String, String>| {
            events.borrow_mut().push(format!("s:{}:{}", tag, attrs.len()));
        };
        let mut end = |tag: &str| events.borrow_mut().push(format!("e:{}", tag));
        let mut text = |value: &str| events.borrow_mut().push(format!("t:{}", value));
        let stats = walk_xml(
            b"<a x=\"1\"><b>t</b><b>u</b></a>",
            None,
            Some(&mut start),
            Some(&mut end),
            Some(&mut text),
        )
        .unwrap();
        let events = events.into_inner();
        assert_eq!(stats.elements, 3);
        assert_eq!(stats.max_depth, 2);
        assert_eq!(stats.attributes, 1);
        assert_eq!(stats.text_bytes, 2);
        assert_eq!(events[0], "s:a:1");
        assert_eq!(events.last().unwrap(), "e:a");
        let mut start = |_tag: &str, _attrs: &BTreeMap<String, String>| {};
        let mut end = |_tag: &str| {};
        let mut text = |_value: &str| {};
        let err = walk_xml(
            b"<a><a><a><a><a></a></a></a></a></a>",
            Some(&XMLLimits { max_depth: 4, ..Default::default() }),
            Some(&mut start),
            Some(&mut end),
            Some(&mut text),
        )
        .unwrap_err();
        assert_eq!(err.code, "xml.too_deep");
    }
}
