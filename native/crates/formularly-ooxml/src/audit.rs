//! Structural audit of equation-bearing `.docx` and `.pptx` packages.
//!
//! The audit reads the Open Packaging Conventions container and the
//! WordprocessingML / PresentationML payloads independently of the writers, so
//! packages produced by any generator can be cross-checked. It verifies:
//!
//! * ZIP integrity, safe entry names, content-type coverage and role checks;
//! * relationship parts, targets and `r:id` / `r:embed` / `r:link` usage;
//! * Word anchors: `w:object` with a VML shape, image preview and
//!   `o:OLEObject` whose ProgID is `Formularly.Equation`, embedded compound
//!   file streams and payload, baseline lowering, display centring and tab
//!   stops, SEQ numbering fields and bookmarks, absence of content controls
//!   around equations, and absence of OMML in own-equation packages;
//! * PowerPoint anchors: `p:graphicFrame` / `p:oleObj` inside
//!   `mc:AlternateContent` with a picture fallback, embedded compound file,
//!   vector media, centring and `(N)` numbering;
//! * vector media: EMF record streams and placeable WMF files (including a
//!   Formularly comment record), PNG chunk/CRC checks and SVG safety checks;
//! * embedded OLE compound files: header, directory, root CLSID, CompObj
//!   ProgID/CLSID, `\x01Ole`, `\x03ObjInfo`, `Formularly Equation` JSON
//!   payload and `Formularly Preview` digest;
//! * custom XML equation stores: item properties, record ids, JSON payloads,
//!   hashes and anchor correspondence;
//! * legacy OMML structure and DSMT artefacts.
//!
//! The public entry points are [`audit_package_bytes`], [`audit_path`] and
//! [`audit_tree`]. The `ooxml-audit` binary wraps them for release checks and
//! has a built-in `--selftest`.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write as _;
use std::io::Read;
use std::path::Path;

// ---------------------------------------------------------------------------
// Fixed vocabulary
// ---------------------------------------------------------------------------

pub const NS_W: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
pub const NS_M: &str = "http://schemas.openxmlformats.org/officeDocument/2006/math";
pub const NS_R: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
pub const NS_WP: &str = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing";
pub const NS_A: &str = "http://schemas.openxmlformats.org/drawingml/2006/main";
pub const NS_PIC: &str = "http://schemas.openxmlformats.org/drawingml/2006/picture";
pub const NS_MC: &str = "http://schemas.openxmlformats.org/markup-compatibility/2006";
pub const NS_A14: &str = "http://schemas.microsoft.com/office/drawing/2010/main";
pub const NS_P: &str = "http://schemas.openxmlformats.org/presentationml/2006/main";
pub const NS_ASVG: &str = "http://schemas.microsoft.com/office/drawing/2016/SVG/main";
pub const NS_CT: &str = "http://schemas.openxmlformats.org/package/2006/content-types";
pub const NS_PR: &str = "http://schemas.openxmlformats.org/package/2006/relationships";
pub const NS_DS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/customXml";
pub const NS_V: &str = "urn:schemas-microsoft-com:vml";
pub const NS_O: &str = "urn:schemas-microsoft-com:office:office";
pub const NS_SVG: &str = "http://www.w3.org/2000/svg";
pub const NS_XML: &str = "http://www.w3.org/XML/1998/namespace";
/// Namespace of the equation store written by 0.3.x writers.
pub const NS_FEO: &str = "urn:formularly:equation:1";
/// Namespace of equation stores written by 0.2 writers.
pub const NS_MEQ: &str = "urn:openmath:eq:1";

pub const CT_RELS: &str = "application/vnd.openxmlformats-package.relationships+xml";
pub const CT_CUSTOM_XML_PROPS: &str =
    "application/vnd.openxmlformats-officedocument.customXmlProperties+xml";
pub const CT_TAGS: &str = "application/vnd.openxmlformats-officedocument.presentationml.tags+xml";
pub const CT_DOCX_MAIN: &str =
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml";
pub const CT_PPTX_MAIN: &str =
    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml";
pub const CT_SLIDE: &str = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml";
pub const CT_SLIDE_LAYOUT: &str =
    "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml";
pub const CT_SLIDE_MASTER: &str =
    "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml";
pub const CT_SETTINGS: &str =
    "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml";
pub const CT_STYLES: &str =
    "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml";
pub const CT_NUMBERING: &str =
    "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml";
pub const CT_OLE: &str = "application/vnd.openxmlformats-officedocument.oleObject";

pub const REL_OFFICE_DOCUMENT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument";
pub const REL_IMAGE: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image";
pub const REL_OLE_OBJECT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject";
pub const REL_TAGS: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags";
pub const REL_CUSTOM_XML: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml";
pub const REL_CUSTOM_XML_PROPS: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps";

/// `a:graphicData` URI PowerPoint uses for embedded OLE objects.
pub const OBJ_INFO_URI: &str = "http://schemas.openxmlformats.org/presentationml/2006/ole";

pub const PROGID: &str = "Formularly.Equation";
pub const PROGID_ALIASES: [&str; 2] = ["Formularly.Equation", "Formularly.Equation.1"];
pub const EQUATION_CLSID: &str = "{14209B92-0A1B-571E-AF61-84383679BB38}";
/// Little-endian byte form of [`EQUATION_CLSID`].
pub const EQUATION_CLSID_BYTES: [u8; 16] = [
    0x92, 0x9B, 0x20, 0x14, 0x1B, 0x0A, 0x1E, 0x57, 0xAF, 0x61, 0x84, 0x38, 0x36, 0x79, 0xBB,
    0x38,
];
pub const OLE_USER_TYPE: &str = "Formularly Equation";
pub const STREAM_COMPOBJ: &str = "\u{1}CompObj";
pub const STREAM_OLE: &str = "\u{1}Ole";
pub const STREAM_OBJINFO: &str = "\u{3}ObjInfo";
pub const STREAM_EQUATION: &str = "Formularly Equation";
pub const STREAM_PREVIEW: &str = "Formularly Preview";
pub const PAYLOAD_FORMAT: &str = "formularly-equation";
pub const PAYLOAD_VERSION: i64 = 1;
pub const PRODUCT_VERSION: &str = "0.4.1.0";

/// Codepoint alphabet for equation ids: Crockford base32 without I, L, O, U.
pub const ID_ALPHABET: &[u8] = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";

const IMPLICIT_REL_KINDS: &[&str] = &[
    "styles",
    "stylesWithEffects",
    "settings",
    "webSettings",
    "fontTable",
    "theme",
    "numbering",
    "footnotes",
    "endnotes",
    "comments",
    "customXmlProps",
    "customXml",
    "slideLayout",
    "slideMaster",
    "presProps",
    "viewProps",
    "tableStyles",
    "printerSettings",
    "core-properties",
    "extended-properties",
    "custom-properties",
    "thumbnail",
    "officeDocument",
];

const EXPLICIT_REL_KINDS: &[&str] = &["image", "tags", "hyperlink", "oleObject"];

const DSMT_MARKERS: &[&[u8]] = &[
    b"Equation.DSMT4",
    b"Equation Native",
    b"AppsMFCC",
    b"DSEquations",
    b"\x4d\x61\x74\x68\x54\x79\x70\x65",
    b"MTEF",
    b"DSMT",
];

const MATH_SLOTS: &[(&str, &[&str])] = &[
    ("f", &["num", "den"]),
    ("rad", &["deg", "e"]),
    ("sSub", &["e", "sub"]),
    ("sSup", &["e", "sup"]),
    ("sSubSup", &["e", "sub", "sup"]),
    ("sPre", &["sub", "sup", "e"]),
    ("nary", &["e"]),
    ("d", &["e"]),
    ("acc", &["e"]),
    ("bar", &["e"]),
    ("func", &["fName", "e"]),
    ("limLow", &["e", "lim"]),
    ("limUpp", &["e", "lim"]),
    ("eqArr", &["e"]),
    ("box", &["e"]),
    ("borderBox", &["e"]),
    ("groupChr", &["e"]),
    ("phant", &["e"]),
    ("m", &["mr"]),
];

/// Build and cache directories that never belong in a delivery tree.
const FORBIDDEN_DIRS: &[&str] = &["node_modules", "__pycache__", ".work", ".git"];

/// Hidden directories that belong in a project tree; other dot-directories are caches.
const ALLOWED_HIDDEN_DIRS: &[&str] = &[".github", ".gitlab", ".well-known", ".config"];

const FOREIGN_FILE_PATTERNS: &[&str] = &[
    "\x6d\x61\x74\x68\x74\x79\x70\x65.exe",
    "mathpage.wll",
    ".tdl",
    ".ppam",
    ".ppamx",
    ".dotm",
    ".wll",
];

// ---------------------------------------------------------------------------
// Report model
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Severity {
    Error,
    Warning,
    Info,
}

impl Severity {
    pub fn as_str(self) -> &'static str {
        match self {
            Severity::Error => "error",
            Severity::Warning => "warning",
            Severity::Info => "info",
        }
    }
}

#[derive(Debug, Clone)]
pub struct Finding {
    pub severity: Severity,
    pub code: String,
    pub message: String,
    pub part: String,
}

impl Finding {
    pub fn to_json(&self) -> Value {
        json!({
            "severity": self.severity.as_str(),
            "code": self.code,
            "message": self.message,
            "part": self.part,
        })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Profile {
    Auto,
    Own,
    Legacy,
}

impl Profile {
    pub fn parse(text: &str) -> Option<Profile> {
        match text {
            "auto" => Some(Profile::Auto),
            "own" => Some(Profile::Own),
            "legacy" => Some(Profile::Legacy),
            _ => None,
        }
    }
    pub fn as_str(self) -> &'static str {
        match self {
            Profile::Auto => "auto",
            Profile::Own => "own",
            Profile::Legacy => "legacy",
        }
    }
}

#[derive(Debug, Clone)]
pub struct AuditOptions {
    pub profile: Profile,
    /// Permit OMML in an own-equation package (for mixed documents).
    pub allow_omml: bool,
    /// Report DSMT artefacts as informational findings instead of errors.
    pub allow_mtef: bool,
    /// Require every own equation anchor to have a custom XML store record.
    pub require_store: bool,
    /// Require vector (EMF/WMF) media for own equations.
    pub require_vector: bool,
    /// Allow an own-profile package with no equation anchor.
    pub allow_empty: bool,
    /// Maximum horizontal distance in EMU from the slide centre.
    pub centre_tolerance_emu: i64,
    /// Additional directory names rejected by a delivery tree scan.
    pub excluded_dirs: Vec<String>,
}

impl Default for AuditOptions {
    fn default() -> Self {
        AuditOptions {
            profile: Profile::Auto,
            allow_omml: false,
            allow_mtef: false,
            require_store: false,
            require_vector: true,
            allow_empty: false,
            centre_tolerance_emu: 12700,
            excluded_dirs: Vec::new(),
        }
    }
}

impl AuditOptions {
    /// Strict own-equation options used by release checks.
    pub fn own() -> Self {
        AuditOptions {
            profile: Profile::Own,
            require_store: true,
            ..AuditOptions::default()
        }
    }
    pub fn legacy() -> Self {
        AuditOptions { profile: Profile::Legacy, ..AuditOptions::default() }
    }
}

#[derive(Debug, Clone)]
pub struct Report {
    pub path: String,
    pub kind: String,
    pub profile: String,
    pub findings: Vec<Finding>,
    pub stats: BTreeMap<String, Value>,
}

impl Report {
    fn new(path: impl Into<String>) -> Report {
        Report {
            path: path.into(),
            kind: String::new(),
            profile: "auto".to_string(),
            findings: Vec::new(),
            stats: BTreeMap::new(),
        }
    }
    pub fn add(&mut self, severity: Severity, code: &str, message: impl Into<String>, part: &str) {
        self.findings.push(Finding {
            severity,
            code: code.to_string(),
            message: message.into(),
            part: part.to_string(),
        });
    }
    pub fn error(&mut self, code: &str, message: impl Into<String>, part: &str) {
        self.add(Severity::Error, code, message, part);
    }
    pub fn warn(&mut self, code: &str, message: impl Into<String>, part: &str) {
        self.add(Severity::Warning, code, message, part);
    }
    pub fn info(&mut self, code: &str, message: impl Into<String>, part: &str) {
        self.add(Severity::Info, code, message, part);
    }
    pub fn errors(&self) -> Vec<&Finding> {
        self.findings.iter().filter(|f| f.severity == Severity::Error).collect()
    }
    pub fn warnings(&self) -> Vec<&Finding> {
        self.findings.iter().filter(|f| f.severity == Severity::Warning).collect()
    }
    pub fn ok(&self) -> bool {
        !self.findings.iter().any(|f| f.severity == Severity::Error)
    }
    pub fn codes(&self) -> BTreeSet<&str> {
        self.findings.iter().map(|f| f.code.as_str()).collect()
    }
    pub fn has_code(&self, code: &str) -> bool {
        self.findings.iter().any(|f| f.code == code)
    }
    pub fn set_stat(&mut self, key: &str, value: impl Into<Value>) {
        self.stats.insert(key.to_string(), value.into());
    }
    pub fn inc_stat(&mut self, key: &str, by: i64) {
        let current = self.stats.get(key).and_then(|v| v.as_i64()).unwrap_or(0);
        self.stats.insert(key.to_string(), json!(current + by));
    }
    pub fn to_json(&self) -> Value {
        let errors = self.errors().len();
        let warnings = self.warnings().len();
        json!({
            "path": self.path,
            "kind": self.kind,
            "profile": self.profile,
            "ok": errors == 0,
            "errors": errors,
            "warnings": warnings,
            "findings": self.findings.iter().map(|f| f.to_json()).collect::<Vec<_>>(),
            "stats": self.stats,
        })
    }
    pub fn to_json_string(&self) -> String {
        serde_json::to_string_pretty(&self.to_json()).unwrap_or_else(|_| "{}".to_string())
    }
    pub fn render_text(&self, strict: bool) -> String {
        let mut out = String::new();
        let status = if self.ok() && !(strict && !self.warnings().is_empty()) { "OK" } else { "FAIL" };
        let _ = writeln!(
            out,
            "{} {} [{}] errors={} warnings={}",
            status,
            self.path,
            if self.kind.is_empty() { &self.profile } else { &self.kind },
            self.errors().len(),
            self.warnings().len()
        );
        for f in &self.findings {
            if f.severity == Severity::Info {
                continue;
            }
            let _ = write!(out, "  {:7} {}: {}", f.severity.as_str().to_uppercase(), f.code, f.message);
            if !f.part.is_empty() {
                let _ = write!(out, " ({})", f.part);
            }
            out.push('\n');
        }
        out
    }
}

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

fn read_u16(data: &[u8], off: usize) -> Option<u16> {
    if off + 2 > data.len() {
        return None;
    }
    Some(u16::from_le_bytes([data[off], data[off + 1]]))
}

fn read_u32(data: &[u8], off: usize) -> Option<u32> {
    if off + 4 > data.len() {
        return None;
    }
    Some(u32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]]))
}

fn read_u64(data: &[u8], off: usize) -> Option<u64> {
    if off + 8 > data.len() {
        return None;
    }
    let mut buf = [0u8; 8];
    buf.copy_from_slice(&data[off..off + 8]);
    Some(u64::from_le_bytes(buf))
}

fn read_i32(data: &[u8], off: usize) -> Option<i32> {
    read_u32(data, off).map(|v| v as i32)
}

fn read_i16(data: &[u8], off: usize) -> Option<i16> {
    read_u16(data, off).map(|v| v as i16)
}

fn read_u32_be(data: &[u8], off: usize) -> Option<u32> {
    if off + 4 > data.len() {
        return None;
    }
    Some(u32::from_be_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]]))
}

/// Validate a Formularly equation id (`eq_` plus twelve Crockford base32 characters).
pub fn is_valid_id(text: &str) -> bool {
    let Some(rest) = text.strip_prefix("eq_") else { return false };
    if rest.len() != 12 {
        return false;
    }
    rest.bytes().all(|b| ID_ALPHABET.contains(&b))
}

/// Parse an equation id out of a part name such as `eqe_<id>.bin`.
pub fn id_from_part_name(part: &str) -> Option<String> {
    let base = part.rsplit('/').next().unwrap_or(part);
    let stem = base.strip_prefix("eqe_")?;
    let stem = stem.split('.').next().unwrap_or(stem);
    if is_valid_id(stem) {
        return Some(stem.to_string());
    }
    let candidate = format!("eq_{stem}");
    if is_valid_id(&candidate) {
        Some(candidate)
    } else {
        None
    }
}

fn is_hex64(text: &str) -> bool {
    text.len() == 64 && text.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn is_guid(text: &str) -> bool {
    let b = text.as_bytes();
    if b.len() != 38 || b[0] != b'{' || b[37] != b'}' {
        return false;
    }
    for (i, ch) in b.iter().enumerate().take(37).skip(1) {
        if matches!(i, 9 | 14 | 19 | 24) {
            if *ch != b'-' {
                return false;
            }
        } else if !ch.is_ascii_hexdigit() {
            return false;
        }
    }
    true
}

fn sha256_hex(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    let digest = hasher.finalize();
    let mut out = String::with_capacity(64);
    for byte in digest {
        let _ = write!(out, "{byte:02x}");
    }
    out
}

fn crc32(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xFFFF_FFFF;
    for &byte in data {
        crc ^= byte as u32;
        for _ in 0..8 {
            let mask = if crc & 1 != 0 { 0xEDB8_8320 } else { 0 };
            crc = (crc >> 1) ^ mask;
        }
    }
    !crc
}

fn parse_pt_value(text: &str) -> Option<f64> {
    let trimmed = text.trim().trim_end_matches("pt").trim();
    trimmed.parse::<f64>().ok()
}

fn unquote_percent(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            let hex = &text[i + 1..i + 3];
            if let Ok(value) = u8::from_str_radix(hex, 16) {
                out.push(value);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

// ---------------------------------------------------------------------------
// XML arena
// ---------------------------------------------------------------------------

#[derive(Debug)]
struct XmlNode {
    parent: Option<usize>,
    children: Vec<usize>,
    ns: String,
    local: String,
    attrs: Vec<(String, String, String)>,
    text: String,
}

#[derive(Debug)]
struct XmlDoc {
    nodes: Vec<XmlNode>,
}

impl XmlDoc {
    fn parse(bytes: &[u8]) -> Result<XmlDoc, String> {
        let text = std::str::from_utf8(bytes).map_err(|e| format!("not UTF-8: {e}"))?;
        let doc = roxmltree::Document::parse(text).map_err(|e| format!("{e}"))?;
        let mut out = XmlDoc { nodes: Vec::new() };
        out.convert(doc.root_element(), None);
        Ok(out)
    }

    fn convert(&mut self, node: roxmltree::Node<'_, '_>, parent: Option<usize>) -> usize {
        let index = self.nodes.len();
        self.nodes.push(XmlNode {
            parent,
            children: Vec::new(),
            ns: node.tag_name().namespace().unwrap_or("").to_string(),
            local: node.tag_name().name().to_string(),
            attrs: node
                .attributes()
                .map(|a| (a.namespace().unwrap_or("").to_string(), a.name().to_string(), a.value().to_string()))
                .collect(),
            text: String::new(),
        });
        let mut text = String::new();
        for child in node.children() {
            if child.is_text() {
                if let Some(t) = child.text() {
                    text.push_str(t);
                }
            } else if child.is_element() {
                let child_index = self.convert(child, Some(index));
                self.nodes[index].children.push(child_index);
            }
        }
        self.nodes[index].text = text;
        index
    }

    fn root(&self) -> usize {
        0
    }

    fn is(&self, n: usize, ns: &str, local: &str) -> bool {
        self.nodes[n].ns == ns && self.nodes[n].local == local
    }

    fn child(&self, n: usize, ns: &str, local: &str) -> Option<usize> {
        self.nodes[n].children.iter().copied().find(|&c| self.is(c, ns, local))
    }

    fn children_named(&self, n: usize, ns: &str, local: &str) -> Vec<usize> {
        self.nodes[n].children.iter().copied().filter(|&c| self.is(c, ns, local)).collect()
    }

    fn children(&self, n: usize) -> &[usize] {
        &self.nodes[n].children
    }

    fn attr(&self, n: usize, ns: &str, local: &str) -> Option<&str> {
        self.nodes[n]
            .attrs
            .iter()
            .find(|(ans, alocal, _)| ans == ns && alocal == local)
            .map(|(_, _, v)| v.as_str())
    }

    /// Attribute with no namespace, e.g. `ProgID`, `style` or `Target`.
    fn attr_plain(&self, n: usize, local: &str) -> Option<&str> {
        self.attr(n, "", local)
    }

    /// First attribute with the local name in any namespace.
    fn attr_local(&self, n: usize, local: &str) -> Option<&str> {
        self.nodes[n]
            .attrs
            .iter()
            .find(|(_, alocal, _)| alocal == local)
            .map(|(_, _, v)| v.as_str())
    }

    fn descendants(&self, n: usize) -> Vec<usize> {
        let mut out = Vec::new();
        let mut stack: Vec<usize> = self.nodes[n].children.iter().rev().copied().collect();
        while let Some(cur) = stack.pop() {
            out.push(cur);
            for &c in self.nodes[cur].children.iter().rev() {
                stack.push(c);
            }
        }
        out
    }

    fn find_descendants(&self, n: usize, ns: &str, local: &str) -> Vec<usize> {
        self.descendants(n).into_iter().filter(|&d| self.is(d, ns, local)).collect()
    }

    fn ancestor(&self, n: usize, ns: &str, local: &str) -> Option<usize> {
        let mut cur = self.nodes[n].parent;
        while let Some(p) = cur {
            if self.is(p, ns, local) {
                return Some(p);
            }
            cur = self.nodes[p].parent;
        }
        None
    }

    fn has_ancestor(&self, n: usize, ns: &str, local: &str) -> bool {
        self.ancestor(n, ns, local).is_some()
    }

    fn direct_text(&self, n: usize) -> &str {
        &self.nodes[n].text
    }

}

// ---------------------------------------------------------------------------
// OPC package
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
#[allow(dead_code)]
struct Rel {
    id: String,
    rel_type: String,
    target: String,
    resolved: String,
    external: bool,
}

impl Rel {
    fn kind(&self) -> &str {
        self.rel_type.rsplit('/').next().unwrap_or(&self.rel_type)
    }
}

#[derive(Debug)]
struct Package {
    parts: BTreeMap<String, Vec<u8>>,
    xml: BTreeMap<String, XmlDoc>,
    content_defaults: BTreeMap<String, String>,
    content_overrides: BTreeMap<String, String>,
    rels: BTreeMap<String, BTreeMap<String, Rel>>,
}

fn rels_source_of(rels_name: &str) -> Option<String> {
    if rels_name == "_rels/.rels" {
        return Some(String::new());
    }
    let (dir, base) = match rels_name.rsplit_once('/') {
        Some((d, b)) => (d, b),
        None => ("", rels_name),
    };
    let parent = match dir.rsplit_once('/') {
        Some((p, "_rels")) => p.to_string(),
        None if dir == "_rels" => String::new(),
        _ => return None,
    };
    let stem = base.strip_suffix(".rels")?;
    if parent.is_empty() {
        Some(stem.to_string())
    } else {
        Some(format!("{parent}/{stem}"))
    }
}

fn rels_part_for(source: &str) -> String {
    if source.is_empty() {
        return "_rels/.rels".to_string();
    }
    match source.rsplit_once('/') {
        Some((dir, base)) => format!("{dir}/_rels/{base}.rels"),
        None => format!("_rels/{source}.rels"),
    }
}

fn resolve_target(source: &str, target: &str) -> String {
    if let Some(stripped) = target.strip_prefix('/') {
        return stripped.to_string();
    }
    let mut stack: Vec<&str> = Vec::new();
    if let Some((dir, _)) = source.rsplit_once('/') {
        for seg in dir.split('/') {
            if seg.is_empty() || seg == "." {
                continue;
            }
            stack.push(seg);
        }
    }
    for seg in target.split('/') {
        match seg {
            "" | "." => {}
            ".." => {
                stack.pop();
            }
            other => stack.push(other),
        }
    }
    stack.join("/")
}

fn rels_escape(source: &str, target: &str) -> bool {
    if target.starts_with('/') {
        return false;
    }
    let mut depth: i32 = source.matches('/').count() as i32;
    for seg in target.split('/') {
        match seg {
            "." | "" => {}
            ".." => {
                depth -= 1;
                if depth < 0 {
                    return true;
                }
            }
            _ => depth += 1,
        }
    }
    false
}

impl Package {
    fn rels_of(&self, source: &str) -> Option<&BTreeMap<String, Rel>> {
        self.rels.get(source)
    }

    fn resolve_rel(&self, source: &str, rid: &str) -> Option<&Rel> {
        self.rels.get(source).and_then(|m| m.get(rid))
    }
}

fn has_doctype_marker(data: &[u8]) -> bool {
    let head = if data.len() > 8192 { &data[..8192] } else { data };
    let text = String::from_utf8_lossy(head).to_ascii_uppercase();
    text.contains("<!DOCTYPE") || text.contains("<!ENTITY")
}

fn load_package(rep: &mut Report, data: &[u8]) -> Option<Package> {
    let cursor = std::io::Cursor::new(data);
    let mut archive = match zip::ZipArchive::new(cursor) {
        Ok(a) => a,
        Err(err) => {
            rep.error("zip.open", format!("not a readable ZIP archive: {err}"), "");
            return None;
        }
    };
    let mut parts: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for i in 0..archive.len() {
        let mut file = match archive.by_index(i) {
            Ok(f) => f,
            Err(err) => {
                rep.error("zip.read", format!("cannot open zip entry {i}: {err}"), "");
                continue;
            }
        };
        if file.is_dir() {
            continue;
        }
        let name = file.name().to_string();
        if !seen.insert(name.clone()) {
            rep.error("zip.duplicate", format!("duplicate zip entry {name:?}"), &name);
            continue;
        }
        if name.starts_with('/') || name.starts_with('\\') || name.contains('\\') {
            rep.error("zip.unsafe-name", format!("unsafe zip entry name {name:?}"), &name);
        }
        if name.split('/').any(|seg| seg == "..") {
            rep.error("zip.unsafe-name", format!("zip entry escapes the package root: {name:?}"), &name);
        }
        if file.encrypted() {
            rep.error("zip.encrypted", format!("zip entry is encrypted: {name:?}"), &name);
        }
        let mut buf = Vec::new();
        if let Err(err) = file.read_to_end(&mut buf) {
            rep.error("zip.read", format!("cannot read {name}: {err}"), &name);
            continue;
        }
        parts.insert(name, buf);
    }
    rep.set_stat("bytes", data.len() as i64);
    rep.set_stat("part_count", parts.len() as i64);

    let mut xml: BTreeMap<String, XmlDoc> = BTreeMap::new();
    let mut xml_parts: i64 = 0;
    for (name, bytes) in &parts {
        if name.ends_with(".xml") || name.ends_with(".rels") {
            if has_doctype_marker(bytes) {
                rep.error("xml.doctype", "XML part declares a DTD or entity", name);
            }
            match XmlDoc::parse(bytes) {
                Ok(doc) => {
                    xml.insert(name.clone(), doc);
                    xml_parts += 1;
                }
                Err(err) => rep.error("xml.parse", format!("XML parse error: {err}"), name),
            }
        }
    }
    rep.set_stat("xml_parts", xml_parts);

    let mut pkg = Package {
        parts,
        xml,
        content_defaults: BTreeMap::new(),
        content_overrides: BTreeMap::new(),
        rels: BTreeMap::new(),
    };
    check_content_types(rep, &mut pkg);
    check_relationships(rep, &mut pkg);
    check_references(rep, &pkg);
    Some(pkg)
}

fn check_content_types(rep: &mut Report, pkg: &mut Package) {
    let name = "[Content_Types].xml";
    let Some(doc) = pkg.xml.get(name) else {
        if !pkg.parts.contains_key(name) {
            rep.error("ct.missing", "package has no [Content_Types].xml", name);
        }
        return;
    };
    let root = doc.root();
    if !doc.is(root, NS_CT, "Types") {
        rep.error("ct.root", "[Content_Types].xml root is not ct:Types", name);
    }
    let mut defaults: BTreeMap<String, String> = BTreeMap::new();
    let mut overrides: BTreeMap<String, String> = BTreeMap::new();
    for child in doc.children(root).to_vec() {
        let ns = doc.nodes[child].ns.as_str();
        let ln = doc.nodes[child].local.as_str();
        if ns != NS_CT {
            rep.error("ct.namespace", format!("unexpected element <{ln}> outside the content-types namespace"), name);
            continue;
        }
        match ln {
            "Default" => {
                let mut ext = doc.attr_plain(child, "Extension").unwrap_or("").to_string();
                let ctype = doc.attr_plain(child, "ContentType").unwrap_or("").to_string();
                if ext.is_empty() || ctype.is_empty() {
                    rep.error("ct.default", "Default entry lacks Extension or ContentType", name);
                    continue;
                }
                if ext.starts_with('.') {
                    rep.error("ct.default", format!("Default Extension {ext:?} must not start with a dot"), name);
                    ext = ext.trim_start_matches('.').to_string();
                }
                let key = ext.to_lowercase();
                if defaults.contains_key(&key) {
                    rep.error("ct.default-duplicate", format!("duplicate Default for extension {key:?}"), name);
                }
                defaults.insert(key, ctype);
            }
            "Override" => {
                let part = doc.attr_plain(child, "PartName").unwrap_or("").to_string();
                let ctype = doc.attr_plain(child, "ContentType").unwrap_or("").to_string();
                if !part.starts_with('/') {
                    rep.error("ct.override", format!("Override PartName {part:?} must start with '/'"), name);
                    continue;
                }
                let key = part[1..].to_string();
                if overrides.contains_key(&key) {
                    rep.error("ct.override-duplicate", format!("duplicate Override for /{key}"), name);
                }
                if ctype.is_empty() {
                    rep.error("ct.override", format!("Override for /{key} lacks ContentType"), name);
                }
                overrides.insert(key, ctype);
            }
            other => rep.warn("ct.unknown-child", format!("unexpected element <{other}> in [Content_Types].xml"), name),
        }
    }
    if overrides.contains_key("[Content_Types].xml") {
        rep.error("ct.override-self", "[Content_Types].xml must not have an Override entry", name);
    }
    let has_rels = pkg.parts.keys().any(|p| p.ends_with(".rels"));
    if has_rels && !defaults.contains_key("rels") {
        rep.error("ct.rels-default", "missing Default for .rels relationships part", name);
    } else if let Some(ct) = defaults.get("rels") {
        if ct != CT_RELS {
            rep.error("ct.rels-type", format!("Default .rels content type is {ct:?}"), name);
        }
    }
    for part in overrides.keys() {
        if !pkg.parts.contains_key(part) {
            rep.error("ct.override-missing", format!("Override for missing part /{part}"), name);
        }
    }
    for part in pkg.parts.keys() {
        if part == name {
            continue;
        }
        let base = part.rsplit('/').next().unwrap_or(part);
        let ext = base.rsplit_once('.').map(|(_, e)| e.to_lowercase()).unwrap_or_default();
        if !overrides.contains_key(part) && !defaults.contains_key(&ext) {
            rep.error("ct.coverage", format!("part /{part} has no content type"), part);
        }
    }
    let expected: &[(&str, &str)] = &[
        ("word/document.xml", CT_DOCX_MAIN),
        ("ppt/presentation.xml", CT_PPTX_MAIN),
        ("word/settings.xml", CT_SETTINGS),
        ("word/styles.xml", CT_STYLES),
        ("word/numbering.xml", CT_NUMBERING),
    ];
    for (part, want) in expected {
        if pkg.parts.contains_key(*part) {
            let got = overrides.get(*part).map(|s| s.as_str()).or_else(|| {
                let ext = part.rsplit_once('.').map(|(_, e)| e.to_lowercase()).unwrap_or_default();
                defaults.get(&ext).map(|s| s.as_str())
            });
            if let Some(got) = got {
                if got != *want {
                    rep.error("ct.role", format!("/{part} has content type {got:?}, expected {want:?}"), part);
                }
            }
        }
    }
    for part in pkg.parts.keys() {
        let base = part.rsplit('/').next().unwrap_or(part);
        let got = overrides.get(part).cloned().or_else(|| {
            let ext = base.rsplit_once('.').map(|(_, e)| e.to_lowercase())?;
            defaults.get(&ext).cloned()
        });
        let Some(got) = got else { continue };
        let is_slide = part.starts_with("ppt/slides/slide") && part.ends_with(".xml");
        let is_layout = part.starts_with("ppt/slideLayouts/slideLayout") && part.ends_with(".xml");
        let is_master = part.starts_with("ppt/slideMasters/slideMaster") && part.ends_with(".xml");
        let is_tag = part.starts_with("ppt/tags/") && part.ends_with(".xml");
        let is_props = part.starts_with("customXml/itemProps") && part.ends_with(".xml");
        let is_embedding = (part.starts_with("word/embeddings/") || part.starts_with("ppt/embeddings/"))
            && part.ends_with(".bin");
        let is_media = part.starts_with("word/media/") || part.starts_with("ppt/media/");
        let want: Option<&str> = if is_slide {
            Some(CT_SLIDE)
        } else if is_layout {
            Some(CT_SLIDE_LAYOUT)
        } else if is_master {
            Some(CT_SLIDE_MASTER)
        } else if is_tag {
            Some(CT_TAGS)
        } else if is_props {
            Some(CT_CUSTOM_XML_PROPS)
        } else if is_embedding {
            Some(CT_OLE)
        } else if is_media && part.ends_with(".emf") {
            Some("image/x-emf")
        } else if is_media && part.ends_with(".wmf") {
            Some("image/x-wmf")
        } else if is_media && part.ends_with(".png") {
            Some("image/png")
        } else if is_media && part.ends_with(".svg") {
            Some("image/svg+xml")
        } else {
            None
        };
        if let Some(want) = want {
            if got != want {
                rep.error("ct.role", format!("/{part} has content type {got:?}, expected {want:?}"), part);
            }
        }
    }
    pkg.content_defaults = defaults;
    pkg.content_overrides = overrides;
}

fn check_relationships(rep: &mut Report, pkg: &mut Package) {
    let mut all_rels: BTreeMap<String, BTreeMap<String, Rel>> = BTreeMap::new();
    let rel_names: Vec<String> =
        pkg.xml.keys().filter(|n| n.ends_with(".rels")).cloned().collect();
    for name in rel_names {
        let doc = &pkg.xml[&name];
        let root = doc.root();
        let Some(source) = rels_source_of(&name) else {
            rep.error("rel.name", format!("unusual relationship part name {name:?}"), &name);
            continue;
        };
        if !source.is_empty() && !pkg.parts.contains_key(&source) {
            rep.error("rel.source", format!("relationships part {name} has no source part /{source}"), &name);
        }
        if !doc.is(root, NS_PR, "Relationships") {
            rep.error("rel.root", "root element is not pr:Relationships", &name);
            continue;
        }
        let mut ids: BTreeMap<String, Rel> = BTreeMap::new();
        for rel in doc.children(root).to_vec() {
            if !doc.is(rel, NS_PR, "Relationship") {
                rep.error("rel.element", "unexpected element inside pr:Relationships", &name);
                continue;
            }
            let rid = doc.attr_plain(rel, "Id").unwrap_or("").to_string();
            let rtype = doc.attr_plain(rel, "Type").unwrap_or("").to_string();
            let target = doc.attr_plain(rel, "Target").unwrap_or("").to_string();
            let mode = doc.attr_plain(rel, "TargetMode").unwrap_or("").to_string();
            if rid.is_empty() {
                rep.error("rel.id", "relationship without Id", &name);
                continue;
            }
            if ids.contains_key(&rid) {
                rep.error("rel.duplicate-id", format!("duplicate relationship Id {rid:?}"), &name);
            }
            if rtype.is_empty() {
                rep.error("rel.type", format!("{rid} has no Type"), &name);
            }
            if target.is_empty() {
                rep.error("rel.target", format!("{rid} has an empty Target"), &name);
                continue;
            }
            if !matches!(mode.as_str(), "" | "Internal" | "External") {
                rep.error("rel.mode", format!("{rid} has invalid TargetMode {mode:?}"), &name);
            }
            let external = mode == "External";
            let mut resolved = String::new();
            if external {
                let first = target.chars().next().unwrap_or(' ');
                let has_scheme = first.is_ascii_alphabetic()
                    && target
                        .split_once(':')
                        .map(|(scheme, _)| scheme.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.')))
                        .unwrap_or(false);
                if !has_scheme {
                    rep.warn("rel.external", format!("{rid} external target {target:?} has no URI scheme"), &name);
                }
            } else {
                resolved = resolve_target(&source, &target);
                if rels_escape(&source, &target) {
                    rep.error("rel.escape", format!("{rid} target {target:?} escapes the package root"), &name);
                }
                if !pkg.parts.contains_key(&resolved) {
                    let alt = resolve_target(&source, &unquote_percent(&target));
                    if pkg.parts.contains_key(&alt) {
                        resolved = alt;
                    } else {
                        rep.error(
                            "rel.dangling",
                            format!(
                                "{rid} ({}) target {target:?} resolves to missing part /{resolved}",
                                rtype.rsplit('/').next().unwrap_or(&rtype)
                            ),
                            &name,
                        );
                    }
                }
            }
            ids.insert(
                rid.clone(),
                Rel { id: rid, rel_type: rtype, target, resolved, external },
            );
        }
        all_rels.insert(source, ids);
    }
    pkg.rels = all_rels;
}

fn check_references(rep: &mut Report, pkg: &Package) {
    let mut referenced: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    for (name, doc) in &pkg.xml {
        if name.ends_with(".rels") {
            continue;
        }
        let src_rels = pkg.rels.get(name);
        let mut used: BTreeSet<String> = BTreeSet::new();
        for n in 0..doc.nodes.len() {
            for (ans, alocal, val) in &doc.nodes[n].attrs {
                if ans == NS_R && !val.is_empty() {
                    used.insert(val.clone());
                    let exists = src_rels.map(|m| m.contains_key(val)).unwrap_or(false);
                    if !exists {
                        rep.error(
                            "rel.unresolved-ref",
                            format!(
                                "{} references {}={val:?} but the part has no such relationship",
                                doc.nodes[n].local, alocal
                            ),
                            name,
                        );
                    }
                }
            }
        }
        referenced.insert(name.clone(), used);
    }
    for (source, ids) in &pkg.rels {
        let used = referenced.get(source);
        for (rid, info) in ids {
            if used.map(|u| u.contains(rid)).unwrap_or(false) {
                continue;
            }
            let kind = info.kind();
            let source_label = if source.is_empty() { "_rels/.rels" } else { source.as_str() };
            if EXPLICIT_REL_KINDS.contains(&kind) {
                rep.error(
                    "rel.orphan",
                    format!("relationship {rid} ({kind} -> {}) is not referenced from the source XML", info.target),
                    source_label,
                );
            } else if !IMPLICIT_REL_KINDS.contains(&kind) {
                rep.warn(
                    "rel.unused",
                    format!("relationship {rid} ({kind} -> {}) is not referenced from the source XML", info.target),
                    source_label,
                );
            }
        }
    }
    let mut targets: BTreeSet<&str> = BTreeSet::new();
    for ids in pkg.rels.values() {
        for info in ids.values() {
            if !info.external && !info.resolved.is_empty() {
                targets.insert(info.resolved.as_str());
            }
        }
    }
    for name in pkg.parts.keys() {
        if name == "[Content_Types].xml" || name.ends_with(".rels") {
            continue;
        }
        if !targets.contains(name.as_str()) && name != "word/document.xml" && name != "ppt/presentation.xml" {
            rep.warn("part.orphan", format!("part /{name} is not the target of any relationship"), name);
        }
    }
}

// ---------------------------------------------------------------------------
// Images and vector media
// ---------------------------------------------------------------------------

fn inspect_png(data: &[u8]) -> Result<(f64, f64), String> {
    if !data.starts_with(b"\x89PNG\r\n\x1a\n") {
        return Err("missing PNG signature".to_string());
    }
    let mut pos = 8usize;
    let mut width = 0u32;
    let mut height = 0u32;
    let mut seen_ihdr = false;
    let mut seen_iend = false;
    while pos + 8 <= data.len() {
        let length = read_u32_be(data, pos).ok_or("truncated chunk header")? as usize;
        let ctype = &data[pos + 4..pos + 8];
        let start = pos + 8;
        let end = start.checked_add(length).ok_or("chunk length overflow")?;
        if end + 4 > data.len() {
            return Err(format!("truncated chunk {:?}", String::from_utf8_lossy(ctype)));
        }
        let payload = &data[start..end];
        let crc = read_u32_be(data, end).unwrap();
        let mut buf = Vec::with_capacity(4 + payload.len());
        buf.extend_from_slice(ctype);
        buf.extend_from_slice(payload);
        if crc32(&buf) != crc {
            return Err(format!("bad CRC in chunk {:?}", String::from_utf8_lossy(ctype)));
        }
        if ctype == b"IHDR" {
            if length != 13 {
                return Err("IHDR length is not 13".to_string());
            }
            width = read_u32_be(payload, 0).ok_or("IHDR truncated")?;
            height = read_u32_be(payload, 4).ok_or("IHDR truncated")?;
            seen_ihdr = true;
        } else if ctype == b"IEND" {
            seen_iend = true;
            break;
        }
        pos = end + 4;
    }
    if !seen_ihdr {
        return Err("missing IHDR".to_string());
    }
    if !seen_iend {
        return Err("missing IEND".to_string());
    }
    if width == 0 || height == 0 {
        return Err("non-positive PNG dimensions".to_string());
    }
    Ok((width as f64, height as f64))
}

/// Read `tEXt` and uncompressed `iTXt` text chunks from a PNG.
fn png_text_chunks(data: &[u8]) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    if !data.starts_with(b"\x89PNG\r\n\x1a\n") {
        return out;
    }
    let mut pos = 8usize;
    while pos + 8 <= data.len() {
        let Some(length) = read_u32_be(data, pos) else { break };
        let length = length as usize;
        let ctype = &data[pos + 4..pos + 8];
        let start = pos + 8;
        let Some(end) = start.checked_add(length) else { break };
        if end + 4 > data.len() {
            break;
        }
        let payload = &data[start..end];
        if ctype == b"tEXt" {
            if let Some(split) = payload.iter().position(|&b| b == 0) {
                let key = String::from_utf8_lossy(&payload[..split]).into_owned();
                let val = String::from_utf8_lossy(&payload[split + 1..]).into_owned();
                out.insert(key, val);
            }
        } else if ctype == b"iTXt" {
            if let Some(split) = payload.iter().position(|&b| b == 0) {
                let key = String::from_utf8_lossy(&payload[..split]).into_owned();
                let rest = &payload[split + 1..];
                if rest.len() >= 2 {
                    let compressed = rest[0] == 1;
                    let mut after = &rest[2..];
                    if let Some(z) = after.iter().position(|&b| b == 0) {
                        after = &after[z + 1..];
                    }
                    if let Some(z) = after.iter().position(|&b| b == 0) {
                        after = &after[z + 1..];
                    }
                    if !compressed {
                        out.insert(key, String::from_utf8_lossy(after).into_owned());
                    }
                }
            }
        }
        pos = end + 4;
    }
    out
}

fn inspect_svg(data: &[u8]) -> Result<(f64, f64), String> {
    let text = std::str::from_utf8(data).map_err(|e| format!("not UTF-8: {e}"))?;
    let doc = roxmltree::Document::parse(text).map_err(|e| format!("not well-formed XML: {e}"))?;
    let root = doc.root_element();
    if root.tag_name().name() != "svg" || root.tag_name().namespace() != Some(NS_SVG) {
        return Err(format!(
            "root element is {:?}, expected svg in the SVG namespace",
            root.tag_name().name()
        ));
    }
    let view_box = root.attribute("viewBox").unwrap_or("");
    let nums: Vec<&str> = view_box
        .split(|c: char| c.is_whitespace() || c == ',')
        .filter(|s| !s.is_empty())
        .collect();
    if nums.len() != 4 {
        return Err("missing or malformed viewBox".to_string());
    }
    let parsed: Vec<f64> = nums
        .iter()
        .map(|s| s.parse::<f64>().map_err(|_| "viewBox is not numeric".to_string()))
        .collect::<Result<_, _>>()?;
    let (w, h) = (parsed[2], parsed[3]);
    if w <= 0.0 || h <= 0.0 {
        return Err("non-positive viewBox".to_string());
    }
    let children: Vec<_> = root.children().filter(|c| c.is_element()).collect();
    if children.is_empty() {
        return Err("empty SVG (no drawing elements)".to_string());
    }
    for node in doc.descendants() {
        if !node.is_element() {
            continue;
        }
        let ln = node.tag_name().name();
        if matches!(ln, "script" | "foreignObject" | "iframe" | "object" | "embed") {
            return Err(format!("active content element <{ln}> in SVG"));
        }
        for attr in node.attributes() {
            let al = attr.name();
            if (al == "href" || al == "src") && !attr.value().is_empty() {
                let v = attr.value();
                if !v.starts_with('#') && !v.starts_with("data:") {
                    return Err(format!("external reference {v:?} in SVG"));
                }
            }
        }
    }
    Ok((w, h))
}

#[derive(Debug, Clone, Default)]
struct CommentInfo {
    has_formularly: bool,
    baseline_16: Option<u16>,
    payload: Option<Value>,
    id: Option<String>,
}

fn parse_formularly_comments(comments: &[Vec<u8>]) -> CommentInfo {
    let mut info = CommentInfo::default();
    for data in comments {
        let lower: Vec<u8> = data.iter().map(|b| b.to_ascii_lowercase()).collect();
        let marker = b"formularly";
        let Some(pos) = lower.windows(marker.len()).position(|w| w == marker) else { continue };
        info.has_formularly = true;
        // A 1/16 pt baseline word may follow the marker directly.
        let after_marker = pos + marker.len();
        if info.baseline_16.is_none() {
            let skip_nul = if data.get(after_marker) == Some(&0) { 1 } else { 0 };
            if let Some(word) = read_u16(data, after_marker + skip_nul) {
                if word > 0 && word < 4096 {
                    info.baseline_16 = Some(word);
                }
            }
        }
        // Parse the first JSON object in the comment payload.
        for (idx, &b) in data.iter().enumerate() {
            if b == b'{' {
                let stream = serde_json::Deserializer::from_slice(&data[idx..]).into_iter::<Value>();
                if let Some(Ok(value)) = stream.into_iter().next() {
                    if value.is_object() {
                        if let Some(v) = value.get("baseline_16pt").and_then(|v| v.as_u64()) {
                            if v <= u16::MAX as u64 {
                                info.baseline_16 = Some(v as u16);
                            }
                        } else if let Some(v) = value
                            .get("baseline_pt")
                            .or_else(|| value.get("depth_pt"))
                            .or_else(|| value.get("baseline"))
                            .and_then(|v| v.as_f64())
                        {
                            let scaled = (v * 16.0).round();
                            if scaled >= 0.0 && scaled <= u16::MAX as f64 {
                                info.baseline_16 = Some(scaled as u16);
                            }
                        }
                        if info.id.is_none() {
                            if let Some(id) = value.get("id").and_then(|v| v.as_str()) {
                                info.id = Some(id.to_string());
                            }
                        }
                        info.payload = Some(value);
                        break;
                    }
                }
            }
        }
    }
    info
}

#[derive(Debug, Clone, Default)]
#[allow(dead_code)]
struct EmfInfo {
    width_pt: f64,
    height_pt: f64,
    records: u32,
    comments: CommentInfo,
}

fn inspect_emf(data: &[u8]) -> Result<EmfInfo, String> {
    if data.len() < 88 {
        return Err("EMF is shorter than the 88-byte header".to_string());
    }
    let rtype = read_u32(data, 0).ok_or("truncated header")?;
    if rtype != 1 {
        return Err(format!("first record type is {rtype}, expected EMR_HEADER (1)"));
    }
    let hsize = read_u32(data, 4).ok_or("truncated header")? as usize;
    if hsize < 88 || hsize > data.len() {
        return Err(format!("EMR_HEADER size {hsize} is invalid"));
    }
    let left = read_i32(data, 8).unwrap_or(0);
    let top = read_i32(data, 12).unwrap_or(0);
    let right = read_i32(data, 16).unwrap_or(0);
    let bottom = read_i32(data, 20).unwrap_or(0);
    let fl = read_i32(data, 24).unwrap_or(0);
    let ft = read_i32(data, 28).unwrap_or(0);
    let fr = read_i32(data, 32).unwrap_or(0);
    let fb = read_i32(data, 36).unwrap_or(0);
    if &data[40..44] != b" EMF" {
        return Err("missing ' EMF' signature at offset 40".to_string());
    }
    let n_bytes = read_u32(data, 48).ok_or("truncated header")? as usize;
    if n_bytes != data.len() {
        return Err(format!("header nBytes {n_bytes} differs from file length {}", data.len()));
    }
    let n_records = read_u32(data, 52).ok_or("truncated header")?;
    let mut pos = hsize;
    let mut count: u32 = 0;
    let mut seen_eof = false;
    let mut comments: Vec<Vec<u8>> = Vec::new();
    while pos + 8 <= data.len() {
        let rec_type = read_u32(data, pos).ok_or("truncated record")?;
        let rec_size = read_u32(data, pos + 4).ok_or("truncated record")? as usize;
        if rec_size < 8 || rec_size % 4 != 0 {
            return Err(format!("record {count} has invalid size {rec_size}"));
        }
        if pos + rec_size > data.len() {
            return Err(format!("record {count} runs past the end of the file"));
        }
        if rec_type == 70 && rec_size >= 12 {
            let data_size = read_u32(data, pos + 8).unwrap_or(0) as usize;
            let cstart = pos + 12;
            let cend = cstart.saturating_add(data_size).min(pos + rec_size);
            if cstart <= cend {
                comments.push(data[cstart..cend].to_vec());
            }
        }
        count += 1;
        pos += rec_size;
        if rec_type == 14 {
            seen_eof = true;
            break;
        }
        if count > 1_000_000 {
            return Err("too many EMF records".to_string());
        }
    }
    if !seen_eof {
        return Err("EMF has no EMR_EOF record".to_string());
    }
    // EMRHEADER.nRecords counts every record including the header (MS-EMF);
    // some writers store the count of records after the header instead, so
    // both conventions are accepted.
    if count != n_records && count + 1 != n_records {
        return Err(format!("header nRecords {n_records} differs from walked record count {count}"));
    }
    let (fw, fh) = ((fr - fl) as f64, (fb - ft) as f64);
    let (bw, bh) = ((right - left) as f64, (bottom - top) as f64);
    let (w_pt, h_pt) = if fw > 0.0 && fh > 0.0 {
        (fw * 72.0 / 2540.0, fh * 72.0 / 2540.0)
    } else if bw > 0.0 && bh > 0.0 {
        (bw * 72.0 / 96.0, bh * 72.0 / 96.0)
    } else {
        return Err("EMF has empty bounds and frame".to_string());
    };
    Ok(EmfInfo {
        width_pt: w_pt,
        height_pt: h_pt,
        records: count,
        comments: parse_formularly_comments(&comments),
    })
}

#[derive(Debug, Clone, Default)]
#[allow(dead_code)]
struct WmfInfo {
    width_pt: f64,
    height_pt: f64,
    placeable: bool,
    records: u32,
    comments: CommentInfo,
}

fn inspect_wmf(data: &[u8]) -> Result<WmfInfo, String> {
    let mut start = 0usize;
    let mut placeable = false;
    let mut width_pt = 0.0;
    let mut height_pt = 0.0;
    if data.len() >= 22 && data[0..4] == [0xD7, 0xCD, 0xC6, 0x9A] {
        placeable = true;
        let mut checksum: u16 = 0;
        for i in 0..10 {
            checksum ^= read_u16(data, i * 2).unwrap_or(0);
        }
        let want = read_u16(data, 20).unwrap_or(0);
        if checksum != want {
            return Err(format!("placeable WMF checksum 0x{want:04X} differs from computed 0x{checksum:04X}"));
        }
        let left = read_i16(data, 6).unwrap_or(0) as f64;
        let top = read_i16(data, 8).unwrap_or(0) as f64;
        let right = read_i16(data, 10).unwrap_or(0) as f64;
        let bottom = read_i16(data, 12).unwrap_or(0) as f64;
        let inch = read_u16(data, 14).unwrap_or(1440) as f64;
        if inch <= 0.0 {
            return Err("placeable WMF has a zero units-per-inch field".to_string());
        }
        width_pt = (right - left) * 72.0 / inch;
        height_pt = (bottom - top) * 72.0 / inch;
        if width_pt <= 0.0 || height_pt <= 0.0 {
            return Err("placeable WMF has non-positive bounds".to_string());
        }
        start = 22;
    }
    if start + 18 > data.len() {
        return Err("WMF is shorter than the 18-byte standard header".to_string());
    }
    let mtype = read_u16(data, start).unwrap_or(0);
    if mtype != 1 && mtype != 2 {
        return Err(format!("WMF header type {mtype} is not 1 (memory) or 2 (disk)"));
    }
    let headersize = read_u16(data, start + 2).unwrap_or(0);
    if headersize != 9 {
        return Err(format!("WMF header size {headersize} is not 9 words"));
    }
    let version = read_u16(data, start + 4).unwrap_or(0);
    if version != 0x0100 && version != 0x0300 && version != 0x0400 {
        return Err(format!("unsupported WMF version 0x{version:04X}"));
    }
    let size_words = read_u32(data, start + 6).unwrap_or(0) as usize;
    let expected_total = start + size_words * 2;
    if size_words == 0 || expected_total != data.len() {
        return Err(format!(
            "WMF header size {size_words} words implies {expected_total} bytes, file has {}",
            data.len()
        ));
    }
    let mut pos = start + 18;
    let end = data.len();
    let mut count: u32 = 0;
    let mut seen_eof = false;
    let mut comments: Vec<Vec<u8>> = Vec::new();
    while pos + 6 <= end {
        let words = read_u32(data, pos).ok_or("truncated WMF record")? as usize;
        if words < 3 {
            return Err(format!("WMF record {count} has size {words} words"));
        }
        let bytes = words * 2;
        if pos + bytes > end {
            return Err(format!("WMF record {count} runs past the end of the file"));
        }
        let function = read_u16(data, pos + 4).unwrap_or(0);
        if function == 0x0626 && words >= 5 {
            // META_ESCAPE: escape function, byte count, data
            let escape_fn = read_u16(data, pos + 6).unwrap_or(0);
            let byte_count = read_u16(data, pos + 8).unwrap_or(0) as usize;
            let dstart = pos + 10;
            let dend = dstart.saturating_add(byte_count).min(pos + bytes);
            if dstart <= dend && (escape_fn == 15 || byte_count > 0) {
                comments.push(data[dstart..dend].to_vec());
            }
        }
        count += 1;
        pos += bytes;
        if function == 0 {
            seen_eof = true;
            break;
        }
        if count > 1_000_000 {
            return Err("too many WMF records".to_string());
        }
    }
    if !seen_eof {
        return Err("WMF has no META_EOF record".to_string());
    }
    Ok(WmfInfo {
        width_pt,
        height_pt,
        placeable,
        records: count,
        comments: parse_formularly_comments(&comments),
    })
}

// ---------------------------------------------------------------------------
// Compound file (OLE storage) reader
// ---------------------------------------------------------------------------

const CFB_SIGNATURE: [u8; 8] = [0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1];
const ENDOFCHAIN: u32 = 0xFFFF_FFFE;
const FREESECT: u32 = 0xFFFF_FFFF;

#[derive(Debug, Clone)]
struct CfbFile {
    streams: BTreeMap<String, Vec<u8>>,
    root_clsid: [u8; 16],
    version: u16,
}

fn cfb_read_chain(
    fat: &[u32],
    start: u32,
    data: &[u8],
    sector_size: usize,
    size_limit: usize,
) -> Result<Vec<u8>, String> {
    if start == ENDOFCHAIN || start == FREESECT {
        return Ok(Vec::new());
    }
    let mut out = Vec::new();
    let mut sid = start;
    let mut visited: BTreeSet<u32> = BTreeSet::new();
    while sid != ENDOFCHAIN {
        if !visited.insert(sid) {
            return Err("cycle in FAT chain".to_string());
        }
        if sid as usize >= fat.len() {
            return Err(format!("FAT chain points at out-of-range sector {sid}"));
        }
        let off = (sid as usize + 1) * sector_size;
        if off + sector_size > data.len() {
            return Err(format!("sector {sid} lies outside the file"));
        }
        out.extend_from_slice(&data[off..off + sector_size]);
        if out.len() >= size_limit && size_limit > 0 {
            break;
        }
        sid = fat[sid as usize];
        if visited.len() > fat.len() + 1 {
            return Err("FAT chain is too long".to_string());
        }
    }
    Ok(out)
}

fn parse_cfb(data: &[u8]) -> Result<CfbFile, String> {
    if data.len() < 512 {
        return Err("compound file is shorter than its header".to_string());
    }
    if data[0..8] != CFB_SIGNATURE {
        return Err("missing compound-file signature".to_string());
    }
    let version = read_u16(data, 26).ok_or("truncated header")?;
    if version != 3 && version != 4 {
        return Err(format!("unsupported compound-file version {version}"));
    }
    let byte_order = read_u16(data, 28).unwrap_or(0);
    if byte_order != 0xFFFE {
        return Err(format!("unsupported byte order 0x{byte_order:04X}"));
    }
    let sector_shift = read_u16(data, 30).unwrap_or(0);
    let sector_size = 1usize << sector_shift;
    if !(sector_shift == 9 || sector_shift == 12) {
        return Err(format!("invalid sector shift {sector_shift}"));
    }
    let mini_shift = read_u16(data, 32).unwrap_or(6);
    let mini_size = 1usize << mini_shift;
    let num_fat_sectors = read_u32(data, 44).unwrap_or(0) as usize;
    let first_dir = read_u32(data, 48).ok_or("truncated header")?;
    let mini_cutoff = read_u32(data, 56).unwrap_or(4096) as usize;
    let first_minifat = read_u32(data, 60).unwrap_or(ENDOFCHAIN);
    let num_minifat = read_u32(data, 64).unwrap_or(0) as usize;
    let first_difat = read_u32(data, 68).unwrap_or(ENDOFCHAIN);
    let num_difat = read_u32(data, 72).unwrap_or(0) as usize;

    let mut fat_sector_ids: Vec<u32> = Vec::new();
    for i in 0..109 {
        let Some(v) = read_u32(data, 76 + i * 4) else { break };
        if v != FREESECT && v != ENDOFCHAIN {
            fat_sector_ids.push(v);
        }
    }
    let mut difat_sid = first_difat;
    let mut visited_difat: BTreeSet<u32> = BTreeSet::new();
    let per_sector = sector_size / 4;
    for _ in 0..num_difat {
        if difat_sid == ENDOFCHAIN || difat_sid == FREESECT || !visited_difat.insert(difat_sid) {
            break;
        }
        let off = (difat_sid as usize + 1) * sector_size;
        if off + sector_size > data.len() {
            return Err("DIFAT sector lies outside the file".to_string());
        }
        for i in 0..per_sector - 1 {
            let v = read_u32(data, off + i * 4).unwrap_or(FREESECT);
            if v != FREESECT && v != ENDOFCHAIN {
                fat_sector_ids.push(v);
            }
        }
        difat_sid = read_u32(data, off + (per_sector - 1) * 4).unwrap_or(ENDOFCHAIN);
    }
    if fat_sector_ids.len() < num_fat_sectors {
        return Err(format!(
            "DIFAT lists {} FAT sectors, header says {num_fat_sectors}",
            fat_sector_ids.len()
        ));
    }
    fat_sector_ids.truncate(num_fat_sectors);
    let mut fat: Vec<u32> = Vec::with_capacity(num_fat_sectors * per_sector);
    for sid in &fat_sector_ids {
        let off = (*sid as usize + 1) * sector_size;
        if off + sector_size > data.len() {
            return Err(format!("FAT sector {sid} lies outside the file"));
        }
        for i in 0..per_sector {
            fat.push(read_u32(data, off + i * 4).unwrap_or(FREESECT));
        }
    }

    let dir_bytes = cfb_read_chain(&fat, first_dir, data, sector_size, usize::MAX)?;
    let mut root_clsid = [0u8; 16];
    let mut root_start: u32 = ENDOFCHAIN;
    let mut root_size: usize = 0;
    let mut raw_streams: Vec<(String, u32, usize)> = Vec::new();
    let entry_size = 128usize;
    let mut found_root = false;
    for chunk in dir_bytes.chunks_exact(entry_size) {
        let obj_type = chunk[66];
        if obj_type == 0 {
            continue;
        }
        let name_len = read_u16(chunk, 64).unwrap_or(0) as usize;
        let units = (name_len / 2).min(32);
        let mut units16: Vec<u16> = Vec::with_capacity(units);
        for i in 0..units {
            units16.push(read_u16(chunk, i * 2).unwrap_or(0));
        }
        while units16.last() == Some(&0) {
            units16.pop();
        }
        let name = String::from_utf16_lossy(&units16);
        let start = read_u32(chunk, 116).unwrap_or(ENDOFCHAIN);
        let mut size = read_u64(chunk, 120).unwrap_or(0) as usize;
        if version == 3 {
            size &= 0xFFFF_FFFF;
        }
        match obj_type {
            5 => {
                found_root = true;
                root_clsid.copy_from_slice(&chunk[80..96]);
                root_start = start;
                root_size = size;
            }
            2 => raw_streams.push((name, start, size)),
            _ => {}
        }
    }
    if !found_root {
        return Err("compound file has no root directory entry".to_string());
    }

    // Mini stream and mini FAT
    let mini_stream = if root_size > 0 {
        cfb_read_chain(&fat, root_start, data, sector_size, root_size)?
    } else {
        Vec::new()
    };
    let mut mini_fat: Vec<u32> = Vec::new();
    if num_minifat > 0 || (first_minifat != ENDOFCHAIN && first_minifat != FREESECT) {
        let mf_bytes = cfb_read_chain(&fat, first_minifat, data, sector_size, usize::MAX)?;
        for chunk in mf_bytes.chunks_exact(4) {
            mini_fat.push(read_u32(chunk, 0).unwrap_or(FREESECT));
        }
        if num_minifat > 0 && mini_fat.len() > num_minifat * per_sector {
            mini_fat.truncate(num_minifat * per_sector);
        }
    }

    let mut streams: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    for (name, start, size) in raw_streams {
        let bytes = if size == 0 {
            Vec::new()
        } else if size < mini_cutoff && !mini_fat.is_empty() {
            let mut out = Vec::with_capacity(size);
            let mut sid = start;
            let mut visited: BTreeSet<u32> = BTreeSet::new();
            while sid != ENDOFCHAIN && out.len() < size {
                if !visited.insert(sid) {
                    return Err("cycle in mini FAT chain".to_string());
                }
                if sid as usize >= mini_fat.len() {
                    return Err(format!("mini FAT chain points at out-of-range mini sector {sid}"));
                }
                let off = sid as usize * mini_size;
                if off + mini_size > mini_stream.len() {
                    return Err(format!("mini sector {sid} lies outside the mini stream"));
                }
                out.extend_from_slice(&mini_stream[off..off + mini_size]);
                sid = mini_fat[sid as usize];
            }
            out.truncate(size);
            out
        } else {
            cfb_read_chain(&fat, start, data, sector_size, size)?
        };
        streams.insert(name, bytes);
    }
    Ok(CfbFile { streams, root_clsid, version })
}

// ---------------------------------------------------------------------------
// Embedded Formularly equation object
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct ObjectInfo {
    pub id: String,
    pub rev: i64,
    pub kind: String,
    pub latex: Option<String>,
    pub width_pt: Option<f64>,
    pub height_pt: Option<f64>,
    pub baseline_pt: Option<f64>,
    pub progid: String,
    pub clsid: String,
    pub preview_sha256: Option<String>,
    pub preview_bytes: Option<usize>,
    pub streams: Vec<String>,
}

#[derive(Debug, Clone)]
#[allow(dead_code)]
struct CompObjInfo {
    clsid: [u8; 16],
    user_type: String,
    clipboard_format: String,
    progid: String,
}

fn clsid_to_string(bytes: &[u8; 16]) -> String {
    format!(
        "{{{:02X}{:02X}{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}-{:02X}{:02X}{:02X}{:02X}{:02X}{:02X}}}",
        bytes[3], bytes[2], bytes[1], bytes[0], bytes[5], bytes[4], bytes[7], bytes[6],
        bytes[8], bytes[9], bytes[10], bytes[11], bytes[12], bytes[13], bytes[14], bytes[15]
    )
}

fn read_compobj_string(data: &[u8], pos: &mut usize) -> Result<String, String> {
    let len = read_u32(data, *pos).ok_or("CompObj stream is truncated")? as usize;
    *pos += 4;
    if len == 0 || len == 0xFFFF_FFFE || len == 0xFFFF_FFFF {
        if len >= 0xFFFF_FFFE {
            *pos = data.len();
        }
        return Ok(String::new());
    }
    if *pos + len > data.len() {
        return Err("CompObj string runs past the end".to_string());
    }
    let mut raw = &data[*pos..*pos + len];
    *pos += len;
    if raw.last() == Some(&0) {
        raw = &raw[..raw.len() - 1];
    }
    Ok(raw.iter().map(|&b| b as char).collect())
}

fn read_compobj_utf16(data: &[u8], pos: &mut usize) -> Result<String, String> {
    let len = read_u32(data, *pos).ok_or("CompObj stream is truncated")? as usize;
    *pos += 4;
    if len == 0 {
        return Ok(String::new());
    }
    if *pos + len > data.len() {
        return Err("CompObj Unicode string runs past the end".to_string());
    }
    let raw = &data[*pos..*pos + len];
    *pos += len;
    let mut units: Vec<u16> = Vec::with_capacity(raw.len() / 2);
    for chunk in raw.chunks_exact(2) {
        units.push(u16::from_le_bytes([chunk[0], chunk[1]]));
    }
    while units.last() == Some(&0) {
        units.pop();
    }
    String::from_utf16(&units).map_err(|_| "CompObj Unicode string is invalid".to_string())
}

fn parse_compobj(data: &[u8]) -> Result<CompObjInfo, String> {
    if data.len() < 28 {
        return Err("CompObj stream is shorter than 28 bytes".to_string());
    }
    // Two 28-byte headers are found in the wild before the CLSID at offset 12:
    // the MS-OLEDS layout (u16 version, u16 byte order, u32 OS version,
    // u32 reserved) and an older u32-version layout (u32 version, u16 byte
    // order, u16 reserved, u32 OS version).
    let standard = read_u16(data, 0) == Some(1) && read_u16(data, 2) == Some(0xFFFE);
    let wide_version = read_u32(data, 0) == Some(1) && read_u16(data, 4) == Some(0xFFFE);
    if !standard && !wide_version {
        return Err("unsupported CompObj header (expected version 1, byte order 0xFFFE)".to_string());
    }
    let mut clsid = [0u8; 16];
    clsid.copy_from_slice(&data[12..28]);
    let mut pos = 28usize;
    let mut user_type = read_compobj_string(data, &mut pos)?;
    let mut clipboard_format = read_compobj_string(data, &mut pos)?;
    let progid = read_compobj_string(data, &mut pos)?;
    if pos + 4 <= data.len() {
        let marker = read_u32(data, pos).unwrap_or(0);
        pos += 4;
        if marker == 0x71B2_39F4 {
            if let Ok(u) = read_compobj_utf16(data, &mut pos) {
                if !u.is_empty() {
                    user_type = u;
                }
            }
            if let Ok(c) = read_compobj_utf16(data, &mut pos) {
                if !c.is_empty() {
                    clipboard_format = c;
                }
            }
        }
    }
    Ok(CompObjInfo { clsid, user_type, clipboard_format, progid })
}

fn json_number(value: &Value, key: &str) -> Option<f64> {
    value.get(key).and_then(|v| v.as_f64()).filter(|f| f.is_finite())
}

fn render_baseline(render: &Value) -> Option<f64> {
    if let Some(v) = json_number(render, "baseline_pt") {
        return Some(v);
    }
    if let Some(v) = json_number(render, "depth_pt") {
        return Some(v);
    }
    if let (Some(h), Some(top)) = (json_number(render, "height_pt"), json_number(render, "baseline_from_top_pt")) {
        return Some(h - top);
    }
    if let Some(v) = json_number(render, "position_halfpoints") {
        return Some(-v / 2.0);
    }
    None
}

fn audit_embedded_object(rep: &mut Report, part: &str, data: &[u8]) -> Option<ObjectInfo> {
    let cfb = match parse_cfb(data) {
        Ok(c) => c,
        Err(err) => {
            rep.error("ole.cfb", format!("malformed compound file: {err}"), part);
            return None;
        }
    };
    if cfb.root_clsid != EQUATION_CLSID_BYTES {
        rep.error(
            "ole.clsid",
            format!(
                "root storage CLSID is {}, expected {EQUATION_CLSID}",
                clsid_to_string(&cfb.root_clsid)
            ),
            part,
        );
    }
    rep.inc_stat("ole_objects", 1);
    rep.set_stat("ole_cfb_version", cfb.version as i64);
    let mut missing: Vec<&str> = Vec::new();
    for name in [STREAM_COMPOBJ, STREAM_OLE, STREAM_OBJINFO, STREAM_EQUATION] {
        if !cfb.streams.contains_key(name) {
            missing.push(name);
        }
    }
    if !missing.is_empty() {
        rep.error(
            "ole.stream",
            format!(
                "compound file lacks required stream(s): {}",
                missing
                    .iter()
                    .map(|s| format!("{s:?}"))
                    .collect::<Vec<_>>()
                    .join(", ")
            ),
            part,
        );
    }
    let mut progid = String::new();
    let mut clsid_str = clsid_to_string(&cfb.root_clsid);
    if let Some(comp) = cfb.streams.get(STREAM_COMPOBJ) {
        match parse_compobj(comp) {
            Ok(info) => {
                clsid_str = clsid_to_string(&info.clsid);
                progid = info.progid.clone();
                if info.clsid != EQUATION_CLSID_BYTES {
                    rep.error(
                        "ole.clsid",
                        format!("CompObj CLSID is {}, expected {EQUATION_CLSID}", clsid_to_string(&info.clsid)),
                        part,
                    );
                }
                if info.progid != PROGID && !info.progid.starts_with(&format!("{PROGID}.")) {
                    rep.error("ole.progid", format!("CompObj ProgID is {:?}, expected {PROGID:?}", info.progid), part);
                }
                if info.user_type != OLE_USER_TYPE {
                    rep.warn(
                        "ole.usertype",
                        format!("CompObj user type is {:?}, expected {OLE_USER_TYPE:?}", info.user_type),
                        part,
                    );
                }
                if info.clipboard_format.is_empty() {
                    rep.warn("ole.compobj", "CompObj clipboard format is empty", part);
                }
            }
            Err(err) => rep.error("ole.compobj", format!("malformed CompObj stream: {err}"), part),
        }
    }
    if let Some(ole) = cfb.streams.get(STREAM_OLE) {
        if ole.len() < 8 {
            rep.error("ole.flags", "OLE stream is shorter than 8 bytes", part);
        } else {
            let version = read_u32(ole, 0).unwrap_or(0);
            let flags = read_u32(ole, 4).unwrap_or(0);
            if version != 0x0200_0001 {
                rep.error("ole.flags", format!("OLE stream version is 0x{version:08X}, expected 0x02000001"), part);
            }
            if flags & 0x1 != 0 {
                rep.error("ole.flags", "OLE stream marks the object as linked; embedded objects must not set bit 0", part);
            }
        }
    }
    if let Some(objinfo) = cfb.streams.get(STREAM_OBJINFO) {
        if objinfo.len() < 4 {
            rep.error("ole.objinfo", "ObjInfo stream is shorter than 4 bytes", part);
        } else {
            let cf = read_u16(objinfo, 2).unwrap_or(0);
            if cf != 0x0003 && cf != 0x0004 {
                rep.warn("ole.objinfo", format!("ObjInfo presentation format is {cf}, expected 3 (metafile) or 4 (bitmap)"), part);
            }
        }
    }
    let raw_payload = cfb.streams.get(STREAM_EQUATION)?;
    let payload: Value = match std::str::from_utf8(raw_payload)
        .map_err(|e| format!("not UTF-8: {e}"))
        .and_then(|text| serde_json::from_str::<Value>(text).map_err(|e| format!("not valid JSON: {e}")))
    {
        Ok(v) => v,
        Err(err) => {
            rep.error("ole.payload", format!("Formularly Equation stream is {err}"), part);
            return None;
        }
    };
    let mut ok = true;
    let mut problem = |rep: &mut Report, msg: String| {
        rep.error("ole.payload", msg, part);
        ok = false;
    };
    if !payload.is_object() {
        problem(rep, "payload is not a JSON object".to_string());
        return None;
    }
    let format_text = payload.get("format").and_then(|v| v.as_str()).unwrap_or("");
    if format_text == PAYLOAD_FORMAT {
        // Canonical payloads (formularly-core) use "version"; embedded-object
        // payloads use "format_version".  Either must equal the payload version.
        let version = payload
            .get("format_version")
            .or_else(|| payload.get("version"))
            .and_then(|v| v.as_i64());
        if version != Some(PAYLOAD_VERSION) {
            problem(rep, format!("payload version is {:?}, expected {PAYLOAD_VERSION}", version));
        }
    } else if format_text == "formularly-equation/1" {
        rep.warn("ole.payload-legacy", "payload uses the earlier formularly-equation/1 format", part);
    } else {
        problem(rep, format!("payload format is {:?}, expected {PAYLOAD_FORMAT:?}", payload.get("format")));
    }
    let id = payload.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if id.is_empty() {
        problem(rep, "payload id is missing or empty".to_string());
    } else if !is_valid_id(&id) {
        problem(rep, format!("payload id {id:?} does not match eq_ plus twelve base32 characters"));
    }
    let rev = payload.get("rev").and_then(|v| v.as_i64()).unwrap_or(0);
    if rev < 1 {
        problem(rep, format!("payload rev {rev} is not a positive integer"));
    }
    let kind = payload.get("kind").and_then(|v| v.as_str()).unwrap_or("display").to_string();
    if kind != "inline" && kind != "display" {
        problem(rep, format!("payload kind {kind:?} is not 'inline' or 'display'"));
    }
    let latex = payload.get("latex").and_then(|v| v.as_str()).map(|s| s.to_string());
    let ast = payload.get("ast");
    let has_ast = ast.map(|v| v.is_object() && v.as_object().map(|m| !m.is_empty()).unwrap_or(false)).unwrap_or(false);
    if !has_ast && latex.as_deref().map(|s| s.trim().is_empty()).unwrap_or(true) {
        rep.error("ole.payload-empty", "payload carries neither an AST nor LaTeX", part);
    }
    if let Some(ast) = ast {
        if !ast.is_object() {
            problem(rep, "payload ast is not a JSON object".to_string());
        }
    }
    let render = payload
        .get("render")
        .or_else(|| payload.get("rendered"))
        .cloned()
        .unwrap_or(Value::Null);
    let mut width_pt = None;
    let mut height_pt = None;
    let mut baseline_pt = None;
    let mut preview_sha256 = None;
    if !render.is_null() {
        if !render.is_object() {
            problem(rep, "payload render is not an object".to_string());
        } else {
            for key in [
                "width_pt",
                "height_pt",
                "baseline_pt",
                "depth_pt",
                "baseline_from_top_pt",
            ] {
                if let Some(v) = render.get(key) {
                    match v.as_f64() {
                        Some(n) if n.is_finite() && n >= 0.0 => {}
                        _ => problem(rep, format!("render.{key} is not a finite non-negative number")),
                    }
                }
            }
            width_pt = json_number(&render, "width_pt");
            height_pt = json_number(&render, "height_pt");
            baseline_pt = render_baseline(&render);
            if let (Some(b), Some(h)) = (baseline_pt, height_pt) {
                if b > h + 0.01 {
                    problem(rep, format!("render baseline {b} exceeds height {h}"));
                }
            }
            if let Some(sha) = render.get("preview_sha256") {
                match sha.as_str() {
                    Some(s) if is_hex64(s) => preview_sha256 = Some(s.to_string()),
                    _ => problem(rep, "render.preview_sha256 is not a 64-character lowercase hex digest".to_string()),
                }
            }
            if let Some(kind) = render.get("preview").and_then(|v| v.as_str()) {
                if !matches!(kind, "png" | "svg" | "emf" | "wmf" | "jpeg" | "gif" | "bmp") {
                    rep.warn("ole.payload", format!("render.preview kind {kind:?} is unusual"), part);
                }
            }
        }
    }
    let preview = cfb.streams.get(STREAM_PREVIEW);
    let preview_bytes = preview.map(|p| p.len());
    if let Some(expected) = &preview_sha256 {
        match preview {
            Some(bytes) => {
                let actual = sha256_hex(bytes);
                if &actual != expected {
                    rep.error(
                        "ole.preview-hash",
                        format!("Formularly Preview digest {actual} differs from render.preview_sha256 {expected}"),
                        part,
                    );
                }
            }
            None => rep.warn("ole.preview-missing", "compound file has no Formularly Preview stream while the payload records a digest", part),
        }
    } else if preview.is_none() {
        rep.warn("ole.preview-missing", "compound file has no Formularly Preview stream", part);
    }
    if !ok {
        return None;
    }
    Some(ObjectInfo {
        id,
        rev,
        kind,
        latex,
        width_pt,
        height_pt,
        baseline_pt,
        progid,
        clsid: clsid_str,
        preview_sha256,
        preview_bytes,
        streams: cfb.streams.keys().cloned().collect(),
    })
}

// ---------------------------------------------------------------------------
// Media pre-pass
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Default)]
struct MediaInfo {
    dims: Option<(f64, f64)>,
    kind: &'static str,
    comments: CommentInfo,
    picture_payload_id: Option<String>,
}

fn inspect_media(rep: &mut Report, pkg: &Package) -> BTreeMap<String, MediaInfo> {
    let mut out: BTreeMap<String, MediaInfo> = BTreeMap::new();
    for (part, data) in &pkg.parts {
        let lower = part.to_lowercase();
        let is_png = lower.ends_with(".png") || data.starts_with(b"\x89PNG");
        let is_svg = lower.ends_with(".svg") || data.trim_ascii_start().starts_with(b"<svg");
        let is_emf = lower.ends_with(".emf") || (data.len() >= 44 && &data[40..44] == b" EMF");
        let is_wmf = lower.ends_with(".wmf") || data.starts_with(&[0xD7, 0xCD, 0xC6, 0x9A]);
        if !(is_png || is_svg || is_emf || is_wmf) {
            continue;
        }
        let mut info = MediaInfo::default();
        if is_png {
            info.kind = "png";
            match inspect_png(data) {
                Ok((w, h)) => {
                    info.dims = Some((w, h));
                    if w <= 2.0 && h <= 2.0 {
                        rep.warn("img.placeholder", format!("PNG is {w}x{h} (placeholder-sized)"), part);
                    }
                    let chunks = png_text_chunks(data);
                    if let Some(raw) = chunks.get("formularly.equation") {
                        if let Ok(value) = serde_json::from_str::<Value>(raw) {
                            if let Some(id) = value.get("id").and_then(|v| v.as_str()) {
                                info.picture_payload_id = Some(id.to_string());
                            }
                        }
                    }
                }
                Err(err) => rep.error("img.invalid", format!("invalid PNG: {err}"), part),
            }
        } else if is_svg {
            info.kind = "svg";
            match inspect_svg(data) {
                Ok((w, h)) => info.dims = Some((w, h)),
                Err(err) => rep.error("img.invalid", format!("invalid SVG: {err}"), part),
            }
            let text = String::from_utf8_lossy(data);
            if text.contains("formularly.equation.picture") || text.contains("formularly-equation") {
                // Picture payload wrappers are valid carriers; the anchor check
                // decides whether a picture alone is acceptable.
                if let Some(pos) = text.find("\"id\"") {
                    let tail = &text[pos..];
                    if let Some(colon) = tail.find(':') {
                        let rest = tail[colon + 1..].trim_start();
                        if let Some(stripped) = rest.strip_prefix('"') {
                            if let Some(end) = stripped.find('"') {
                                let candidate = &stripped[..end];
                                if is_valid_id(candidate) {
                                    info.picture_payload_id = Some(candidate.to_string());
                                }
                            }
                        }
                    }
                }
            }
        } else if is_emf {
            info.kind = "emf";
            match inspect_emf(data) {
                Ok(emf) => {
                    info.dims = Some((emf.width_pt, emf.height_pt));
                    info.comments = emf.comments;
                    if let Some(id) = info.comments.id.clone() {
                        info.picture_payload_id = Some(id);
                    }
                }
                Err(err) => rep.error("img.invalid", format!("invalid EMF: {err}"), part),
            }
        } else if is_wmf {
            info.kind = "wmf";
            match inspect_wmf(data) {
                Ok(wmf) => {
                    if wmf.placeable {
                        info.dims = Some((wmf.width_pt, wmf.height_pt));
                    } else {
                        rep.warn("media.wmf-header", "WMF has no placeable header; Word relies on it for size", part);
                    }
                    info.comments = wmf.comments;
                    if let Some(id) = info.comments.id.clone() {
                        info.picture_payload_id = Some(id);
                    }
                }
                Err(err) => rep.error("img.invalid", format!("invalid WMF: {err}"), part),
            }
        }
        if (is_emf || is_wmf)
            && !info.comments.has_formularly
            && part.rsplit('/').next().map(|b| b.starts_with("eqe_")).unwrap_or(false)
        {
            rep.warn("media.comment-missing", "vector equation picture has no Formularly comment record", part);
        }
        if info.kind == "emf" || info.kind == "wmf" {
            rep.inc_stat("vector_media", 1);
        }
        rep.inc_stat(&format!("media_{}", info.kind), 1);
        out.insert(part.clone(), info);
    }
    out
}

fn media_is_vector(media: &BTreeMap<String, MediaInfo>, part: &str) -> bool {
    match media.get(part).map(|m| m.kind) {
        Some("emf") | Some("wmf") => true,
        Some(_) => false,
        None => {
            let lower = part.to_lowercase();
            lower.ends_with(".emf") || lower.ends_with(".wmf")
        }
    }
}

fn is_formularly_progid(progid: &str) -> bool {
    PROGID_ALIASES.contains(&progid)
}

fn is_dsmt_progid(progid: &str) -> bool {
    progid.starts_with("Equation.") || progid == "DSEquations"
}

fn detect_own_anchor(pkg: &Package) -> bool {
    for doc in pkg.xml.values() {
        for n in 0..doc.nodes.len() {
            let node = &doc.nodes[n];
            if node.ns == NS_O && node.local == "OLEObject" {
                let progid = doc.attr_plain(n, "ProgID").or_else(|| doc.attr_plain(n, "progid")).unwrap_or("");
                if is_formularly_progid(progid) {
                    return true;
                }
            }
            if node.ns == NS_P && node.local == "oleObj" {
                let progid = doc.attr_plain(n, "progId").or_else(|| doc.attr_plain(n, "progid")).unwrap_or("");
                if is_formularly_progid(progid) {
                    return true;
                }
            }
        }
    }
    false
}

fn count_omml(pkg: &Package) -> i64 {
    let mut count = 0i64;
    for doc in pkg.xml.values() {
        for n in 0..doc.nodes.len() {
            if doc.nodes[n].ns == NS_M && doc.nodes[n].local == "oMath" {
                count += 1;
            }
        }
    }
    count
}

// ---------------------------------------------------------------------------
// Shared DOCX/PPTX helpers
// ---------------------------------------------------------------------------

fn main_part_for(pkg: &Package, fallback: &str) -> String {
    if let Some(rels) = pkg.rels.get("") {
        for rel in rels.values() {
            if rel.rel_type == REL_OFFICE_DOCUMENT && !rel.external && !rel.resolved.is_empty() {
                return rel.resolved.clone();
            }
        }
    }
    fallback.to_string()
}

fn parse_equation_tag(tag: &str) -> Option<(String, bool)> {
    if let Some(rest) = tag.strip_prefix("eqe:v1:") {
        if is_valid_id(rest) {
            return Some((rest.to_string(), false));
        }
    }
    for prefix in ["meq:", "eqe:", "feq:v1:"] {
        if let Some(rest) = tag.strip_prefix(prefix) {
            if is_valid_id(rest) {
                return Some((rest.to_string(), true));
            }
        }
    }
    None
}

fn is_equation_bookmark(name: &str) -> bool {
    for prefix in ["meqnum_", "eqnum_", "eqe_"] {
        if let Some(core) = name.strip_prefix(prefix) {
            let candidate = format!("eq_{core}");
            if is_valid_id(&candidate) {
                return true;
            }
        }
    }
    false
}

fn check_ignorable(rep: &mut Report, doc: &XmlDoc, part: &str) {
    let root = doc.root();
    if let Some(ign) = doc.attr(root, NS_MC, "Ignorable") {
        for token in ign.split_whitespace() {
            if token == "mc" {
                rep.error("mce.ignorable", "mc:Ignorable lists the Markup Compatibility prefix 'mc'", part);
            }
        }
    }
}

fn check_alternate_content(rep: &mut Report, doc: &XmlDoc, part: &str) -> i64 {
    let mut count = 0i64;
    let mut targets = vec![doc.root()];
    targets.extend(doc.find_descendants(doc.root(), NS_MC, "AlternateContent"));
    for ac in targets {
        if !doc.is(ac, NS_MC, "AlternateContent") {
            continue;
        }
        count += 1;
        let choices = doc.children_named(ac, NS_MC, "Choice");
        let fallbacks = doc.children_named(ac, NS_MC, "Fallback");
        if choices.len() != 1 || fallbacks.len() != 1 {
            rep.error(
                "mce.structure",
                format!(
                    "mc:AlternateContent has {} Choice and {} Fallback children",
                    choices.len(),
                    fallbacks.len()
                ),
                part,
            );
            continue;
        }
        let req = doc.attr_plain(choices[0], "Requires").unwrap_or("");
        if req.trim().is_empty() {
            rep.error("mce.requires", "mc:Choice has an empty Requires attribute", part);
        }
        let fb = fallbacks[0];
        if doc.children(fb).is_empty() && doc.direct_text(fb).trim().is_empty() {
            rep.error("mce.fallback-empty", "mc:Fallback is empty", part);
        }
    }
    count
}

fn check_fields_and_bookmarks(rep: &mut Report, doc: &XmlDoc, part: &str) {
    let mut depth: i64 = 0;
    let mut starts: BTreeMap<String, String> = BTreeMap::new();
    let mut names: BTreeSet<String> = BTreeSet::new();
    let mut ref_targets: Vec<String> = Vec::new();
    for n in 0..doc.nodes.len() {
        let node = &doc.nodes[n];
        if node.ns == NS_W && node.local == "instrText" {
            let tokens: Vec<&str> = node.text.split_whitespace().collect();
            for pair in tokens.windows(2) {
                if pair[0].eq_ignore_ascii_case("REF") {
                    let target = pair[1].trim_matches(|c| c == '"' || c == '\\');
                    if !target.is_empty() {
                        ref_targets.push(target.to_string());
                    }
                }
            }
        }
        if node.ns == NS_W && node.local == "fldChar" {
            match doc.attr(n, NS_W, "fldCharType").unwrap_or("") {
                "begin" => depth += 1,
                "separate" => {
                    if depth <= 0 {
                        rep.error("docx.field", "fldChar separate without a matching begin", part);
                    }
                }
                "end" => {
                    depth -= 1;
                    if depth < 0 {
                        rep.error("docx.field", "fldChar end without a matching begin", part);
                        depth = 0;
                    }
                }
                _ => {}
            }
        } else if node.ns == NS_W && node.local == "bookmarkStart" {
            let bid = doc.attr(n, NS_W, "id");
            let bname = doc.attr(n, NS_W, "name").unwrap_or("").to_string();
            match bid {
                None => rep.error("docx.bookmark", "bookmarkStart without w:id", part),
                Some(id) => {
                    if starts.contains_key(id) {
                        rep.error("docx.bookmark", format!("duplicate bookmark id {id:?}"), part);
                    } else {
                        starts.insert(id.to_string(), bname.clone());
                    }
                }
            }
            if !bname.is_empty() && !names.insert(bname.clone()) {
                rep.error("docx.bookmark", format!("duplicate bookmark name {bname:?}"), part);
            }
        } else if node.ns == NS_W && node.local == "bookmarkEnd" {
            let bid = doc.attr(n, NS_W, "id").unwrap_or("");
            if starts.remove(bid).is_none() {
                rep.error("docx.bookmark", format!("bookmarkEnd without matching start (id {bid:?})"), part);
            }
        }
    }
    if depth != 0 {
        rep.error("docx.field", format!("unbalanced field characters (final depth {depth})"), part);
    }
    for (bid, bname) in starts {
        rep.error("docx.bookmark", format!("bookmarkStart {bname:?} (id {bid}) is never closed"), part);
    }
    for target in ref_targets {
        if !names.contains(&target) {
            rep.error("docx.ref-missing", format!("REF field points at missing bookmark {target:?}"), part);
        }
    }
}

fn docx_story_parts(pkg: &Package) -> Vec<String> {
    let mut out = Vec::new();
    for (name, doc) in &pkg.xml {
        if name.ends_with(".rels") {
            continue;
        }
        let root = doc.root();
        if doc.nodes[root].ns == NS_W
            && matches!(
                doc.nodes[root].local.as_str(),
                "document" | "hdr" | "ftr" | "footnotes" | "endnotes" | "comments"
            )
        {
            out.push(name.clone());
        }
    }
    out
}

fn docx_content_width(pkg: &Package, main: &str) -> i64 {
    let mut width = 12240i64;
    let mut left = 1440i64;
    let mut right = 1440i64;
    if let Some(doc) = pkg.xml.get(main) {
        for sect in doc.find_descendants(doc.root(), NS_W, "sectPr") {
            if let Some(pg) = doc.child(sect, NS_W, "pgSz") {
                if let Some(v) = doc.attr(pg, NS_W, "w").and_then(|s| s.parse::<i64>().ok()) {
                    width = v;
                }
            }
            if let Some(mar) = doc.child(sect, NS_W, "pgMar") {
                if let Some(v) = doc.attr(mar, NS_W, "left").and_then(|s| s.parse::<i64>().ok()) {
                    left = v;
                }
                if let Some(v) = doc.attr(mar, NS_W, "right").and_then(|s| s.parse::<i64>().ok()) {
                    right = v;
                }
            }
            break;
        }
    }
    (width - left - right).max(720)
}

fn check_docx_compat(rep: &mut Report, pkg: &Package) {
    let Some(doc) = pkg.xml.get("word/settings.xml") else {
        rep.warn("docx.settings", "word/settings.xml is missing", "word/settings.xml");
        return;
    };
    let mut value: Option<String> = None;
    for n in doc.find_descendants(doc.root(), NS_W, "compatSetting") {
        if doc.attr(n, NS_W, "name").map(|s| s.eq_ignore_ascii_case("compatibilitymode")).unwrap_or(false) {
            value = doc.attr(n, NS_W, "val").map(|s| s.to_string());
        }
    }
    match value.as_deref() {
        Some("15") => {
            rep.set_stat("compatibility_mode", "15");
        }
        other => {
            rep.error(
                "docx.compat-mode",
                format!("compatibilityMode is {other:?}; Word opens the document in Compatibility Mode (expected 15)"),
                "word/settings.xml",
            );
        }
    }
}

fn paragraph_tab_stops(doc: &XmlDoc, p: usize) -> Vec<(String, i64)> {
    let mut out = Vec::new();
    let Some(ppr) = doc.child(p, NS_W, "pPr") else { return out };
    let Some(tabs) = doc.child(ppr, NS_W, "tabs") else { return out };
    for tab in doc.children_named(tabs, NS_W, "tab") {
        let val = doc.attr(tab, NS_W, "val").unwrap_or("").to_string();
        let pos = doc.attr(tab, NS_W, "pos").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
        out.push((val, pos));
    }
    out
}

fn paragraph_instr(doc: &XmlDoc, p: usize) -> String {
    let mut out = Vec::new();
    for n in std::iter::once(p).chain(doc.descendants(p)) {
        if doc.nodes[n].ns == NS_W && doc.nodes[n].local == "instrText" {
            out.push(doc.nodes[n].text.clone());
        } else if doc.nodes[n].ns == NS_W && doc.nodes[n].local == "fldSimple" {
            if let Some(instr) = doc.attr(n, NS_W, "instr") {
                out.push(instr.to_string());
            }
        }
    }
    out.join(" ")
}

fn paragraph_visible_text(doc: &XmlDoc, p: usize) -> String {
    let mut out = String::new();
    for n in doc.descendants(p) {
        if doc.nodes[n].ns == NS_W && doc.nodes[n].local == "t" {
            out.push_str(&doc.nodes[n].text);
        }
    }
    out
}

fn parse_vml_style(style: &str) -> (Option<f64>, Option<f64>) {
    let mut width = None;
    let mut height = None;
    for piece in style.split(';') {
        let Some((key, value)) = piece.split_once(':') else { continue };
        let key = key.trim().to_lowercase();
        let value = value.trim();
        if key == "width" {
            width = parse_pt_value(value);
        } else if key == "height" {
            height = parse_pt_value(value);
        }
    }
    (width, height)
}

fn find_parenthesised_numbers(text: &str) -> Vec<i64> {
    let bytes = text.as_bytes();
    let mut out = Vec::new();
    let mut i = 0usize;
    while i < bytes.len() {
        if bytes[i] == b'(' {
            let mut k = i + 1;
            while k < bytes.len() && bytes[k].is_ascii_whitespace() {
                k += 1;
            }
            let mut last_digits: Option<(usize, usize)> = None;
            while k < bytes.len() {
                let b = bytes[k];
                if b.is_ascii_digit() {
                    let ds = k;
                    while k < bytes.len() && bytes[k].is_ascii_digit() {
                        k += 1;
                    }
                    last_digits = Some((ds, k));
                } else if b == b'.' || b == b'-' {
                    k += 1;
                } else {
                    break;
                }
            }
            let mut close = k;
            while close < bytes.len() && bytes[close].is_ascii_whitespace() {
                close += 1;
            }
            if close < bytes.len() && bytes[close] == b')' {
                if let Some((ds, de)) = last_digits {
                    if de > ds {
                        if let Ok(v) = text[ds..de].parse::<i64>() {
                            out.push(v);
                        }
                    }
                }
                i = close + 1;
                continue;
            }
        }
        i += 1;
    }
    out
}

// ---------------------------------------------------------------------------
// Custom XML equation store
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
#[allow(dead_code)]
struct StoreRecord {
    id: String,
    part: String,
    rev: Option<i64>,
    kind: Option<String>,
    latex: Option<String>,
    has_ast: bool,
    assets: Vec<String>,
}

fn store_namespace(root_ns: &str) -> bool {
    root_ns == NS_FEO || root_ns == NS_MEQ || root_ns.starts_with("urn:eqe:equation:v1")
}

fn audit_custom_xml(
    rep: &mut Report,
    pkg: &Package,
    anchors: &[AnchorRecord],
    own_mode: bool,
    opts: &AuditOptions,
    host_part: &str,
) -> BTreeMap<String, StoreRecord> {
    let mut records: BTreeMap<String, StoreRecord> = BTreeMap::new();
    let mut store_parts: Vec<String> = Vec::new();
    for (part, doc) in &pkg.xml {
        if !part.starts_with("customXml/") || part.ends_with(".rels") {
            continue;
        }
        let root = doc.root();
        if doc.nodes[root].local == "equations" && store_namespace(&doc.nodes[root].ns) {
            store_parts.push(part.clone());
        }
    }
    rep.set_stat("custom_xml_stores", store_parts.len() as i64);
    for part in &store_parts {
        let doc = &pkg.xml[part];
        let root = doc.root();
        let store_ns = doc.nodes[root].ns.clone();
        let legacy_ns = store_ns == NS_MEQ || store_ns.starts_with("urn:eqe:equation:v1");
        if legacy_ns && own_mode {
            rep.warn("sidecar.legacy-ns", format!("equation store uses the legacy namespace {store_ns}"), part);
        }
        // Host relationship
        let related_from_host = pkg
            .rels_of(host_part)
            .map(|m| m.values().any(|r| r.rel_type == REL_CUSTOM_XML && r.resolved == *part))
            .unwrap_or(false);
        if !related_from_host {
            rep.warn("store.unlinked", format!("equation store /{part} is not related from /{host_part}"), part);
        }
        // Item properties
        let rels_name = rels_part_for(part);
        let mut prop_part: Option<String> = None;
        if pkg.xml.contains_key(&rels_name) {
            if let Some(rels) = pkg.rels_of(part) {
                for rel in rels.values() {
                    if rel.rel_type == REL_CUSTOM_XML_PROPS {
                        prop_part = Some(rel.resolved.clone());
                    } else if !rel.external {
                        rep.warn("sidecar.rels", format!("unexpected relationship {} on equation store", rel.rel_type), part);
                    }
                }
            }
        } else {
            rep.warn("sidecar.props", format!("equation store /{part} has no item properties relationship"), part);
        }
        if let Some(prop) = &prop_part {
            match pkg.xml.get(prop) {
                Some(pdoc) => {
                    let proot = pdoc.root();
                    if !pdoc.is(proot, NS_DS, "datastoreItem") {
                        rep.error("sidecar.props", "item properties root is not ds:datastoreItem", prop);
                    }
                    let item_id = pdoc.attr(proot, NS_DS, "itemID").unwrap_or("");
                    if !is_guid(item_id) {
                        rep.error("sidecar.item-id", format!("ds:itemID {item_id:?} is not a GUID"), prop);
                    }
                    let has_schema_ref = pdoc
                        .child(proot, NS_DS, "schemaRefs")
                        .map(|sr| !pdoc.children_named(sr, NS_DS, "schemaRef").is_empty())
                        .unwrap_or(false);
                    if !has_schema_ref {
                        rep.warn("sidecar.schema-ref", "item properties have no ds:schemaRef", prop);
                    }
                }
                None => rep.error("sidecar.props", format!("item properties part /{prop} is missing"), part),
            }
        }
        // Records
        for eq in std::iter::once(root).chain(doc.descendants(root)).collect::<Vec<_>>() {
            if doc.nodes[eq].local != "equation" {
                continue;
            }
            let ns = doc.nodes[eq].ns.as_str();
            if eq != root && !store_namespace(ns) && ns != store_ns {
                continue;
            }
            let id = doc.attr_plain(eq, "id").unwrap_or("").to_string();
            if id.is_empty() {
                rep.error("sidecar.record-id", "equation record has no id", part);
                continue;
            }
            if !is_valid_id(&id) {
                rep.error("sidecar.record-id", format!("equation record id {id:?} is not an eq_ identifier"), part);
            }
            if records.contains_key(&id) {
                rep.error("sidecar.duplicate-record", format!("duplicate equation record id {id:?}"), part);
            }
            let rev = doc.attr_plain(eq, "rev").and_then(|s| s.parse::<i64>().ok());
            let kind = doc.attr_plain(eq, "kind").map(|s| s.to_string());
            let mut latex: Option<String> = None;
            let mut ast_present = false;
            let mut assets: Vec<String> = Vec::new();
            for child in doc.children(eq).to_vec() {
                let ln = doc.nodes[child].local.clone();
                let text = doc.direct_text(child).trim().to_string();
                match ln.as_str() {
                    "payload" => {
                        // Canonical store records wrap the whole equation payload
                        // as JSON inside <feq:payload>.
                        if !text.is_empty() {
                            match serde_json::from_str::<Value>(&text) {
                                Ok(value) => {
                                    if value.get("ast").map(|a| a.is_object()).unwrap_or(false) {
                                        ast_present = true;
                                    }
                                    if let Some(l) = value.get("latex").and_then(|v| v.as_str()) {
                                        latex = Some(l.to_string());
                                    }
                                }
                                Err(err) => rep.error("sidecar.json", format!("record {id}: payload is not valid JSON: {err}"), part),
                            }
                        }
                    }
                    "ast" => {
                        if text.is_empty() {
                            ast_present = false;
                        } else {
                            match serde_json::from_str::<Value>(&text) {
                                Ok(_) => ast_present = true,
                                Err(err) => rep.error("sidecar.ast-json", format!("record {id}: ast is not valid JSON: {err}"), part),
                            }
                        }
                    }
                    "latex" => {
                        latex = Some(doc.direct_text(child).to_string());
                    }
                    "hashes" => {
                        for key in ["semantic", "format"] {
                            if let Some(val) = doc.attr_plain(child, key) {
                                if !val.is_empty() && !is_hex64(val) {
                                    rep.error("sidecar.hash", format!("record {id}: {key} hash is not 64 lowercase hex characters"), part);
                                }
                            }
                        }
                    }
                    "style" | "numbering" | "anchor" | "assets" | "extra" => {
                        if !text.is_empty() {
                            match serde_json::from_str::<Value>(&text) {
                                Ok(value) => {
                                    if ln == "assets" {
                                        if let Some(map) = value.as_object() {
                                            for v in map.values() {
                                                if let Some(s) = v.as_str() {
                                                    assets.push(s.to_string());
                                                }
                                            }
                                        }
                                    }
                                }
                                Err(err) => rep.error(
                                    "sidecar.json",
                                    format!("record {id}: {ln} is not valid JSON: {err}"),
                                    part,
                                ),
                            }
                        }
                    }
                    _ => {}
                }
            }
            if own_mode {
                if latex.as_deref().map(|s| s.trim().is_empty()).unwrap_or(true) && !ast_present {
                    rep.error("sidecar.empty", format!("record {id} carries neither LaTeX nor AST data"), part);
                } else if !ast_present {
                    rep.warn("sidecar.ast-missing", format!("record {id} has no AST payload (lossless editing needs it)"), part);
                }
            }
            records.insert(
                id.clone(),
                StoreRecord { id, part: part.clone(), rev, kind, latex, has_ast: ast_present, assets },
            );
        }
    }
    rep.set_stat("sidecar_records", records.len() as i64);

    if records.is_empty() && !anchors.is_empty() && !store_parts.is_empty() {
        if opts.require_store && own_mode {
            rep.error("sidecar.missing-store", "equation anchors exist but the custom XML store has no records", "");
        } else {
            rep.warn("sidecar.missing-store", "equation anchors exist but the custom XML store has no records", "");
        }
    }
    if records.is_empty() && !anchors.is_empty() && store_parts.is_empty() && own_mode {
        if opts.require_store {
            rep.error("sidecar.missing-store", "package has equation anchors but no custom XML equation store", "");
        } else {
            rep.warn("sidecar.missing-store", "package has equation anchors but no custom XML equation store", "");
        }
    }
    let anchor_ids: BTreeSet<&str> = anchors.iter().map(|a| a.id.as_str()).filter(|s| !s.is_empty()).collect();
    for anchor in anchors {
        if anchor.id.is_empty() {
            continue;
        }
        match records.get(&anchor.id) {
            Some(rec) => {
                if let (Some(a), Some(b)) = (anchor.rev, rec.rev) {
                    if a != b {
                        rep.warn(
                            "sidecar.rev-mismatch",
                            format!("equation {} revision {a} differs from stored record revision {b}", anchor.id),
                            &rec.part,
                        );
                    }
                }
                for asset in &rec.assets {
                    if asset.contains('/') && !pkg.parts.contains_key(asset) {
                        rep.error("sidecar.asset-missing", format!("record {} asset /{asset} is missing", anchor.id), &rec.part);
                    }
                }
            }
            None => {
                if !store_parts.is_empty() {
                    rep.error("sidecar.missing-record", format!("equation anchor {:?} has no record in the custom XML store", anchor.id), &anchor.part);
                }
            }
        }
    }
    for (id, rec) in &records {
        if !anchor_ids.contains(id.as_str()) {
            if own_mode {
                rep.error("sidecar.orphan-record", format!("custom XML record {id:?} has no equation anchor"), &rec.part);
            } else {
                rep.warn("sidecar.orphan-record", format!("custom XML record {id:?} has no equation anchor"), &rec.part);
            }
        }
    }
    records
}

// ---------------------------------------------------------------------------
// DOCX checks
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Default)]
#[allow(dead_code)]
struct AnchorRecord {
    part: String,
    id: String,
    rev: Option<i64>,
    kind: String,
    numbered: bool,
    width_pt: Option<f64>,
    height_pt: Option<f64>,
    baseline_pt: Option<f64>,
    media_part: String,
    embedding_part: String,
}

fn check_docx_sdts(
    rep: &mut Report,
    pkg: &Package,
    doc: &XmlDoc,
    part: &str,
    own_mode: bool,
) {
    let mut schemes: BTreeSet<String> = BTreeSet::new();
    for sdt in doc.find_descendants(doc.root(), NS_W, "sdt") {
        let sdtpr = doc.child(sdt, NS_W, "sdtPr");
        let content = doc.child(sdt, NS_W, "sdtContent");
        let (Some(sdtpr), Some(content)) = (sdtpr, content) else {
            rep.error("docx.sdt", "w:sdt lacks sdtPr or sdtContent", part);
            continue;
        };
        let tag = doc
            .child(sdtpr, NS_W, "tag")
            .and_then(|t| doc.attr(t, NS_W, "val"))
            .unwrap_or("")
            .to_string();
        let lock = doc
            .child(sdtpr, NS_W, "lock")
            .and_then(|l| doc.attr(l, NS_W, "val"))
            .unwrap_or("")
            .to_string();
        let mut has_math = false;
        let mut has_picture = false;
        let mut has_own_object = false;
        for d in doc.descendants(content) {
            if doc.nodes[d].ns == NS_M && matches!(doc.nodes[d].local.as_str(), "oMath" | "oMathPara") {
                has_math = true;
            }
            if doc.nodes[d].ns == NS_A && doc.nodes[d].local == "blip" {
                has_picture = true;
            }
            if doc.nodes[d].ns == NS_O && doc.nodes[d].local == "OLEObject" {
                let progid = doc.attr_plain(d, "ProgID").or_else(|| doc.attr_plain(d, "progid")).unwrap_or("");
                if is_formularly_progid(progid) {
                    has_own_object = true;
                }
            }
            if doc.nodes[d].ns == NS_V && doc.nodes[d].local == "imagedata" {
                if let Some(rid) = doc.attr(d, NS_R, "id") {
                    if let Some(rel) = pkg.resolve_rel(part, rid) {
                        if id_from_part_name(&rel.resolved).is_some() {
                            has_own_object = true;
                        }
                    }
                }
            }
        }
        let parsed = parse_equation_tag(&tag);
        if let Some((eid, legacy)) = &parsed {
            schemes.insert(if *legacy {
                if tag.starts_with("meq:") {
                    "meq".to_string()
                } else if tag.starts_with("feq:") {
                    "feq".to_string()
                } else {
                    "eqe".to_string()
                }
            } else {
                "eqe:v1".to_string()
            });
            if *legacy && own_mode {
                rep.error("docx.legacy-tag", format!("equation content control uses legacy tag {tag:?} for {eid}"), part);
            }
            if own_mode {
                rep.error("own.content-control", format!("equation {eid} is wrapped in a w:sdt content control"), part);
            }
            if matches!(lock.as_str(), "sdtLocked" | "contentLocked") {
                if own_mode {
                    rep.error("docx.sdt-lock", format!("equation content control {eid} is locked ({lock})"), part);
                } else {
                    rep.warn("docx.sdt-lock", format!("equation content control {eid} is locked ({lock})"), part);
                }
            }
        } else if has_own_object && own_mode {
            rep.error("own.content-control", "own equation is wrapped in a w:sdt content control", part);
        } else if !tag.is_empty() && (tag.to_lowercase().contains("eq") || has_math || has_picture) {
            rep.warn("docx.tag-unknown", format!("equation content control has unrecognised tag {tag:?}"), part);
        } else if has_own_object && !own_mode {
            // allowed in legacy documents
        }
    }
    if schemes.contains("meq") && schemes.contains("eqe:v1") {
        rep.error("docx.tag-mixed", "document mixes meq: and eqe:v1: equation tags", "");
    } else if schemes.contains("eqe") && schemes.contains("eqe:v1") {
        rep.error("docx.tag-mixed", "document mixes eqe: and eqe:v1: equation tags", "");
    }
    if !schemes.is_empty() {
        rep.set_stat("tag_schemes", json!(schemes.into_iter().collect::<Vec<_>>()));
    }
}

fn check_docx(
    rep: &mut Report,
    pkg: &Package,
    opts: &AuditOptions,
    own_mode: bool,
    media: &BTreeMap<String, MediaInfo>,
) -> Vec<AnchorRecord> {
    let main = main_part_for(pkg, "word/document.xml");
    rep.set_stat("main_part", main.clone());
    let Some(doc) = pkg.xml.get(&main) else {
        rep.error("docx.main", format!("main document part /{main} is missing or not well-formed"), &main);
        return Vec::new();
    };
    let root = doc.root();
    if !doc.is(root, NS_W, "document") {
        rep.error("docx.root", "main document root is not w:document", &main);
    }
    match doc.child(root, NS_W, "body") {
        None => {
            rep.error("docx.body", "w:document has no w:body", &main);
            return Vec::new();
        }
        Some(body) => {
            let children = doc.children(body);
            let ends_with_sect = children
                .last()
                .map(|&c| doc.is(c, NS_W, "sectPr"))
                .unwrap_or(false);
            if !ends_with_sect {
                rep.error("docx.sectPr", "w:body does not end with w:sectPr", &main);
            }
        }
    }
    check_docx_compat(rep, pkg);
    let content_width = docx_content_width(pkg, &main);
    rep.set_stat("text_width_twips", content_width);

    let stories = docx_story_parts(pkg);
    let mut anchors: Vec<AnchorRecord> = Vec::new();
    let mut numbered_values: Vec<i64> = Vec::new();
    let mut numbered_paragraphs = 0i64;
    let mut omath_count = 0i64;
    let mut omathpara_count = 0i64;
    let mut drawings_total = 0i64;

    for part in &stories {
        let Some(doc) = pkg.xml.get(part) else { continue };
        let root = doc.root();
        check_fields_and_bookmarks(rep, doc, part);
        check_ignorable(rep, doc, part);
        check_alternate_content(rep, doc, part);
        check_docx_sdts(rep, pkg, doc, part, own_mode);

        // OMML scan and validation
        for n in 0..doc.nodes.len() {
            let node = &doc.nodes[n];
            if node.ns != NS_M {
                continue;
            }
            if node.local == "oMath" {
                omath_count += 1;
            } else if node.local == "oMathPara" {
                omathpara_count += 1;
            }
        }
        let mut units: Vec<usize> = Vec::new();
        for n in 0..doc.nodes.len() {
            let node = &doc.nodes[n];
            if node.ns == NS_M && node.local == "oMathPara" {
                units.push(n);
            } else if node.ns == NS_M && node.local == "oMath" {
                let parent_in_para = doc
                    .nodes[n]
                    .parent
                    .map(|p| doc.nodes[p].ns == NS_M && doc.nodes[p].local == "oMathPara")
                    .unwrap_or(false);
                if !parent_in_para {
                    units.push(n);
                }
            }
        }
        for unit in units {
            check_omml_unit(rep, doc, unit, part, false);
        }

        // Paragraph checks: tab stops, numbering, SEQ fields
        for p in doc.find_descendants(root, NS_W, "p") {
            // A wrapper paragraph that contains a nested w:p (content control
            // markup) is not a real text paragraph of its own.
            if !doc.find_descendants(p, NS_W, "p").is_empty() {
                continue;
            }
            let stops = paragraph_tab_stops(doc, p);
            if !stops.is_empty() {
                let positions: Vec<i64> = stops.iter().map(|(_, pos)| *pos).collect();
                let mut sorted = positions.clone();
                sorted.sort_unstable();
                if positions != sorted {
                    rep.error("docx.tabs", format!("tab stops are not in ascending order: {positions:?}"), part);
                }
                for (val, pos) in &stops {
                    if *pos <= 0 || *pos > content_width {
                        rep.warn(
                            "docx.tabs",
                            format!("{val} tab stop at {pos} lies outside the {content_width}-twip text column"),
                            part,
                        );
                    }
                }
            }
            let instr = paragraph_instr(doc, p);
            let has_seq = instr.to_uppercase().contains("SEQ");
            if !has_seq {
                continue;
            }
            numbered_paragraphs += 1;
            let visible = paragraph_visible_text(doc, p);
            let mut values = find_parenthesised_numbers(&visible);
            if values.is_empty() {
                let mut digits = Vec::new();
                for t in doc.find_descendants(p, NS_W, "t") {
                    let text = doc.direct_text(t).trim();
                    if !text.is_empty() && text.bytes().all(|b| b.is_ascii_digit()) {
                        if let Ok(v) = text.parse::<i64>() {
                            digits.push(v);
                        }
                    }
                }
                if !digits.is_empty() {
                    rep.error(
                        "docx.number-format",
                        format!("cached equation number is {digits:?} without parentheses; expected (N)"),
                        part,
                    );
                    values = digits;
                }
            }
            numbered_values.extend(values);
            let has_bookmark = doc
                .find_descendants(p, NS_W, "bookmarkStart")
                .iter()
                .any(|&b| doc.attr(b, NS_W, "name").map(is_equation_bookmark).unwrap_or(false));
            if !has_bookmark {
                rep.warn("docx.numbering", "numbered equation paragraph has no number bookmark", part);
            }
        }

        // Own OLE anchors
        for n in 0..doc.nodes.len() {
            let node = &doc.nodes[n];
            if !(node.ns == NS_O && node.local == "OLEObject") {
                continue;
            }
            let progid = doc
                .attr_plain(n, "ProgID")
                .or_else(|| doc.attr_plain(n, "progid"))
                .unwrap_or("")
                .to_string();
            if !is_formularly_progid(&progid) {
                if is_dsmt_progid(&progid) {
                    // The package-wide DSMT scan covers this case.
                } else if !progid.is_empty() {
                    rep.warn("own.unknown-ole", format!("unrecognised embedded OLE ProgID {progid:?}"), part);
                }
                continue;
            }
            rep.inc_stat("own_anchors", 1);
            let Some(obj) = doc.ancestor(n, NS_W, "object") else {
                rep.error("own.vml-missing", "Formularly OLEObject is not inside w:object", part);
                continue;
            };
            let otype = doc.attr_plain(n, "Type").unwrap_or("");
            if otype != "Embed" {
                rep.error("own.ole-attributes", format!("o:OLEObject Type is {otype:?}, expected Embed"), part);
            }
            if let Some(draw) = doc.attr_plain(n, "DrawAspect") {
                if draw != "Content" {
                    rep.warn("own.ole-attributes", format!("o:OLEObject DrawAspect is {draw:?}, expected Content"), part);
                }
            }
            let shape_id_attr = doc.attr_plain(n, "ShapeID").unwrap_or("");
            if shape_id_attr.is_empty() {
                rep.warn("own.ole-attributes", "o:OLEObject has no ShapeID", part);
            }
            if doc.attr_plain(n, "ObjectID").map(|v| v.trim().is_empty()).unwrap_or(true) {
                rep.warn("own.ole-attributes", "o:OLEObject has no ObjectID", part);
            }
            let shapes = doc.find_descendants(obj, NS_V, "shape");
            let shape = shapes
                .iter()
                .copied()
                .find(|&s| doc.attr_plain(s, "id") == Some(shape_id_attr))
                .or_else(|| shapes.first().copied());
            let Some(shape) = shape else {
                rep.error("own.vml-missing", "w:object has no v:shape", part);
                continue;
            };
            if !shape_id_attr.is_empty() && doc.attr_plain(shape, "id") != Some(shape_id_attr) {
                rep.error("own.vml-missing", format!("o:OLEObject ShapeID {shape_id_attr:?} does not match any v:shape"), part);
            }
            let alt = doc.attr_plain(shape, "alt").unwrap_or("");
            if alt.trim().is_empty() {
                rep.warn("own.alt-text", "equation v:shape has no alt text", part);
            }
            let (vml_w, vml_h) = parse_vml_style(doc.attr_plain(shape, "style").unwrap_or(""));

            // Preview picture relationship
            let mut media_part = String::new();
            let imagedata = doc
                .child(shape, NS_V, "imagedata")
                .or_else(|| doc.find_descendants(shape, NS_V, "imagedata").first().copied());
            if let Some(img) = imagedata {
                if let Some(rid) = doc.attr(img, NS_R, "id") {
                    match pkg.resolve_rel(part, rid) {
                        Some(rel) if !rel.external => {
                            media_part = rel.resolved.clone();
                            if !media_part.starts_with("word/media/") {
                                rep.error(
                                    "own.picture-missing",
                                    format!("equation picture /{media_part} is not under word/media/"),
                                    part,
                                );
                            }
                            let vector = media_is_vector(media, &media_part);
                            if !vector {
                                if opts.require_vector && own_mode {
                                    rep.error(
                                        "own.raster-media",
                                        format!("equation picture /{media_part} is raster; use EMF or WMF so it stays sharp"),
                                        &media_part,
                                    );
                                } else {
                                    rep.warn(
                                        "own.raster-media",
                                        format!("equation picture /{media_part} is raster; EMF or WMF keeps it sharp"),
                                        &media_part,
                                    );
                                }
                            }
                            if !pkg.parts.contains_key(&media_part) {
                                rep.error("own.picture-missing", format!("equation picture /{media_part} is missing"), part);
                            } else if id_from_part_name(&media_part).is_none() {
                                rep.warn(
                                    "own.part-name",
                                    format!("equation picture /{media_part} is not named eqe_<id>.<ext>"),
                                    &media_part,
                                );
                            }
                        }
                        Some(_) => rep.error("own.picture-missing", "equation picture relationship is external", part),
                        None => rep.error(
                            "own.picture-missing",
                            format!("v:imagedata r:id {rid:?} is not in the part relationships"),
                            part,
                        ),
                    }
                } else {
                    rep.error("own.picture-missing", "v:imagedata has no r:id", part);
                }
            } else {
                rep.error("own.picture-missing", "v:shape has no v:imagedata picture", part);
            }

            // Embedded object relationship
            let mut embedding_part = String::new();
            let mut obj_info: Option<ObjectInfo> = None;
            let mut id_from_name: Option<String> = None;
            let ole_rid = doc.attr(n, NS_R, "id").unwrap_or("");
            match pkg.resolve_rel(part, ole_rid) {
                Some(rel) if !rel.external => {
                    embedding_part = rel.resolved.clone();
                    if !embedding_part.starts_with("word/embeddings/") {
                        rep.error(
                            "own.embedding-path",
                            format!("embedded object /{embedding_part} is not under word/embeddings/"),
                            &embedding_part,
                        );
                    }
                    match id_from_part_name(&embedding_part) {
                        Some(id) => id_from_name = Some(id),
                        None => rep.error(
                            "own.part-name",
                            format!("embedded object /{embedding_part} is not named eqe_<id>.bin"),
                            &embedding_part,
                        ),
                    }
                    if let Some(bytes) = pkg.parts.get(&embedding_part) {
                        obj_info = audit_embedded_object(rep, &embedding_part, bytes);
                    } else {
                        rep.error("own.embedding-missing", format!("embedded object /{embedding_part} is missing"), part);
                    }
                }
                Some(_) => rep.error("own.embedding-missing", "o:OLEObject relationship is external", part),
                None => rep.error(
                    "own.embedding-missing",
                    format!("o:OLEObject r:id {ole_rid:?} is not in the part relationships"),
                    part,
                ),
            }

            // Identity between part names, payload and anchor
            let anchor_id = obj_info
                .as_ref()
                .map(|o| o.id.clone())
                .or_else(|| id_from_name.clone())
                .unwrap_or_default();
            if let (Some(info), Some(named)) = (&obj_info, &id_from_name) {
                if &info.id != named {
                    rep.error(
                        "own.payload-id",
                        format!("embedded object payload id {:?} differs from part name id {named:?}", info.id),
                        &embedding_part,
                    );
                }
            }
            if let Some(info) = &obj_info {
                if let Some(media_id) = id_from_part_name(&media_part) {
                    if media_id != info.id {
                        rep.error(
                            "own.payload-id",
                            format!("picture part id {media_id:?} differs from payload id {:?}", info.id),
                            &media_part,
                        );
                    }
                }
            }

            // Paragraph context
            let para = doc.ancestor(n, NS_W, "p");
            let numbered = para
                .map(|p| paragraph_instr(doc, p).to_uppercase().contains("SEQ"))
                .unwrap_or(false);
            let kind = obj_info
                .as_ref()
                .map(|o| o.kind.clone())
                .unwrap_or_else(|| {
                    if numbered || para.map(|p| !paragraph_tab_stops(doc, p).is_empty()).unwrap_or(false) {
                        "display".to_string()
                    } else {
                        "inline".to_string()
                    }
                });

            // Baseline lowering on the run
            let run = doc.ancestor(n, NS_W, "r");
            let position = run.and_then(|r| {
                let rpr = doc.child(r, NS_W, "rPr")?;
                let pos = doc
                    .child(rpr, NS_W, "position")
                    .or_else(|| doc.find_descendants(rpr, NS_W, "position").first().copied())?;
                doc.attr(pos, NS_W, "val")?.parse::<i64>().ok()
            });
            if let Some(pos_node) = run.and_then(|r| doc.child(r, NS_W, "rPr")).and_then(|rpr| doc.child(rpr, NS_W, "position")) {
                if doc.attr(pos_node, NS_W, "val").and_then(|v| v.parse::<i64>().ok()).is_none() {
                    rep.error("docx.position", format!("w:position value {:?} is not an integer", doc.attr(pos_node, NS_W, "val")), part);
                }
            }
            let baseline = obj_info.as_ref().and_then(|o| o.baseline_pt);
            if kind == "inline" {
                if let Some(b) = baseline {
                    let expected = -((b * 2.0).round() as i64);
                    match position {
                        None if expected == 0 => {}
                        None => rep.error(
                            "anchor.baseline-missing",
                            format!("inline equation {anchor_id} has no w:position; expected {expected} half-points"),
                            part,
                        ),
                        Some(p) if p != expected => rep.error(
                            "anchor.baseline-mismatch",
                            format!("inline equation {anchor_id} has w:position {p}, expected {expected} (baseline {b} pt)"),
                            part,
                        ),
                        _ => {}
                    }
                } else if position.is_none() {
                    rep.warn("anchor.baseline-missing", format!("inline equation {anchor_id} has no w:position lowering"), part);
                }
            } else if let Some(p) = position {
                if p < 0 {
                    rep.warn("anchor.display-lowered", format!("display equation {anchor_id} is lowered with w:position {p}"), part);
                }
            }

            // Size agreement
            let dxa = doc.attr(obj, NS_W, "dxaOrig").and_then(|s| s.parse::<i64>().ok());
            let dya = doc.attr(obj, NS_W, "dyaOrig").and_then(|s| s.parse::<i64>().ok());
            if dxa.is_none() || dya.is_none() {
                rep.error("anchor.orig-size-missing", format!("w:object for {anchor_id} lacks w:dxaOrig/w:dyaOrig"), part);
            }
            if let Some(info) = &obj_info {
                if let Some(w) = info.width_pt {
                    if let Some(dxa) = dxa {
                        let expected = (w * 20.0).round() as i64;
                        if (dxa - expected).abs() > 1 {
                            rep.error("anchor.size-mismatch", format!("w:dxaOrig {dxa} differs from payload width {w} pt ({expected} twips)"), part);
                        }
                    }
                    if let Some(vw) = vml_w {
                        if (vw - w).abs() > 0.2 {
                            rep.error("anchor.size-mismatch", format!("VML width {vw} pt differs from payload width {w} pt"), part);
                        }
                    }
                    if let Some(media_info) = media.get(&media_part) {
                        if let Some((mw, mh)) = media_info.dims {
                            let tolerance = (w * 0.05).max(0.5);
                            if (mw - w).abs() > tolerance {
                                rep.warn("media.size-mismatch", format!("picture width {mw:.2} pt differs from payload width {w} pt"), &media_part);
                            }
                            if let (Some(h), Some(mh)) = (info.height_pt, Some(mh)) {
                                let _ = mh;
                                if (mh - h).abs() > (h * 0.05).max(0.5) {
                                    rep.warn("media.size-mismatch", format!("picture height {mh:.2} pt differs from payload height {h} pt"), &media_part);
                                }
                            }
                        }
                    }
                }
                if let Some(h) = info.height_pt {
                    if let Some(dya) = dya {
                        let expected = (h * 20.0).round() as i64;
                        if (dya - expected).abs() > 1 {
                            rep.error("anchor.size-mismatch", format!("w:dyaOrig {dya} differs from payload height {h} pt ({expected} twips)"), part);
                        }
                    }
                    if let Some(vh) = vml_h {
                        if (vh - h).abs() > 0.2 {
                            rep.error("anchor.size-mismatch", format!("VML height {vh} pt differs from payload height {h} pt"), part);
                        }
                    }
                }
                // Picture comment payload identity and baseline agreement
                if let Some(media_info) = media.get(&media_part) {
                    if let Some(mid) = &media_info.picture_payload_id {
                        if mid != &info.id {
                            rep.error("media.payload-id", format!("picture comment payload id {mid:?} differs from embedded payload id {:?}", info.id), &media_part);
                        }
                    }
                    if let (Some(word), Some(b)) = (media_info.comments.baseline_16, info.baseline_pt) {
                        let expected = (b * 16.0).round() as u16;
                        if word != expected {
                            rep.warn("media.baseline-mismatch", format!("picture comment baseline {word}/16 pt differs from payload baseline {b} pt"), &media_part);
                        }
                    }
                    if let (Some(expected), Some(bytes)) = (&info.preview_sha256, pkg.parts.get(&media_part)) {
                        if &sha256_hex(bytes) != expected {
                            rep.warn("media.preview-differs", "picture part differs from the object's Formularly Preview stream", &media_part);
                        }
                    }
                }
            }

            // Display centring
            if kind == "display" {
                if let Some(p) = para {
                    let stops = paragraph_tab_stops(doc, p);
                    let centre_want = content_width / 2;
                    let centre_ok = stops.iter().any(|(v, pos)| v == "center" && (*pos - centre_want).abs() <= 20);
                    // Paragraph justification centre also centres the display
                    // equation (used by the native writer instead of tab stops).
                    let jc_centre = doc
                        .child(p, NS_W, "pPr")
                        .and_then(|ppr| doc.child(ppr, NS_W, "jc"))
                        .and_then(|jc| doc.attr(jc, NS_W, "val"))
                        .map(|v| v == "center")
                        .unwrap_or(false);
                    let centre_ok = centre_ok || jc_centre;
                    let right_ok = stops.iter().any(|(v, pos)| v == "right" && (*pos - content_width).abs() <= 20);
                    if !centre_ok {
                        rep.error(
                            "anchor.display-tabs-missing",
                            format!("display equation {anchor_id} paragraph has no centre tab stop at {centre_want} twips"),
                            part,
                        );
                    }
                    if numbered && !right_ok {
                        rep.error(
                            "anchor.display-tabs-missing",
                            format!("numbered display equation {anchor_id} paragraph has no right tab stop at {content_width} twips"),
                            part,
                        );
                    }
                    let jc = doc
                        .child(p, NS_W, "pPr")
                        .and_then(|ppr| doc.child(ppr, NS_W, "jc"))
                        .and_then(|j| doc.attr(j, NS_W, "val"))
                        .unwrap_or("");
                    let run_tabs: Vec<usize> = doc
                        .find_descendants(p, NS_W, "tab")
                        .into_iter()
                        .filter(|&t| doc.nodes[t].parent.map(|par| doc.nodes[par].ns == NS_W && doc.nodes[par].local == "r").unwrap_or(false))
                        .collect();
                    let tab_before = run_tabs.iter().any(|&t| t < n);
                    let tab_after = run_tabs.iter().any(|&t| t > n);
                    if jc != "center" && !(tab_before && centre_ok) {
                        rep.error(
                            "anchor.display-not-centred",
                            format!("display equation {anchor_id} is not centred (no leading w:tab or centred paragraph)"),
                            part,
                        );
                    }
                    if numbered && !tab_after {
                        rep.warn(
                            "anchor.display-not-centred",
                            format!("numbered display equation {anchor_id} has no trailing w:tab before its number"),
                            part,
                        );
                    }
                }
            }

            anchors.push(AnchorRecord {
                part: part.clone(),
                id: anchor_id,
                rev: obj_info.as_ref().map(|o| o.rev),
                kind,
                numbered,
                width_pt: obj_info.as_ref().and_then(|o| o.width_pt),
                height_pt: obj_info.as_ref().and_then(|o| o.height_pt),
                baseline_pt: baseline,
                media_part: media_part.clone(),
                embedding_part,
            });
        }

        // Picture-only equations and generic drawing checks
        let mut docpr_ids: BTreeSet<String> = BTreeSet::new();
        for n in 0..doc.nodes.len() {
            let node = &doc.nodes[n];
            if node.ns == NS_W && node.local == "drawing" {
                drawings_total += 1;
                for docpr in doc.find_descendants(n, NS_WP, "docPr") {
                    if let Some(id) = doc.attr_plain(docpr, "id") {
                        if !docpr_ids.insert(id.to_string()) {
                            rep.error("docx.docpr-id", format!("duplicate wp:docPr id {id:?}"), part);
                        }
                    }
                }
                check_docx_drawing(rep, pkg, doc, part, n, media, own_mode);
            } else if node.ns == NS_W && node.local == "pict" && !doc.has_ancestor(n, NS_W, "object") {
                for img in doc.find_descendants(n, NS_V, "imagedata") {
                    if let Some(rid) = doc.attr(img, NS_R, "id") {
                        if let Some(rel) = pkg.resolve_rel(part, rid) {
                            if is_own_media(&rel.resolved, media) {
                                rep.error(
                                    "own.picture-only",
                                    format!("equation picture /{} is not an embedded Formularly object", rel.resolved),
                                    part,
                                );
                            }
                        }
                    }
                }
            }
        }
    }

    // Content-control anchors (legacy equation markup) participate in the
    // store correspondence check as well.
    for part in &stories {
        let Some(doc) = pkg.xml.get(part) else { continue };
        for sdt in doc.find_descendants(doc.root(), NS_W, "sdt") {
            let tag = doc
                .child(sdt, NS_W, "sdtPr")
                .and_then(|pr| doc.child(pr, NS_W, "tag"))
                .and_then(|t| doc.attr(t, NS_W, "val"))
                .unwrap_or("");
            if let Some((id, _legacy)) = parse_equation_tag(tag) {
                if !anchors.iter().any(|a| a.id == id && a.part == *part) {
                    anchors.push(AnchorRecord { part: part.clone(), id, ..AnchorRecord::default() });
                }
            }
        }
    }
    rep.set_stat("drawings", drawings_total);
    rep.set_stat("oMath_count", omath_count);
    rep.set_stat("oMathPara_count", omathpara_count);
    rep.set_stat("numbered_equations", numbered_paragraphs);
    rep.set_stat("numbered_values", json!(numbered_values));
    if !numbered_values.is_empty() {
        let sequential = numbered_values.iter().enumerate().all(|(i, v)| *v == (i as i64) + 1);
        if !sequential {
            rep.warn("docx.numbering", format!("cached equation numbers are not sequential: {numbered_values:?}"), "");
        }
    }
    if own_mode && omath_count > 0 && !opts.allow_omml {
        rep.error(
            "own.omml-present",
            format!("package contains {omath_count} OMML equation unit(s); Word would open its equation editor"),
            &main,
        );
    }
    rep.set_stat("equation_anchors", anchors.len() as i64);
    anchors
}

fn is_own_media(part: &str, media: &BTreeMap<String, MediaInfo>) -> bool {
    if id_from_part_name(part).is_some() {
        return true;
    }
    media
        .get(part)
        .map(|m| m.picture_payload_id.is_some() || m.comments.has_formularly)
        .unwrap_or(false)
}

fn check_docx_drawing(
    rep: &mut Report,
    pkg: &Package,
    doc: &XmlDoc,
    part: &str,
    drawing: usize,
    media: &BTreeMap<String, MediaInfo>,
    own_mode: bool,
) {
    let inline = doc.child(drawing, NS_WP, "inline");
    let anchor = doc.child(drawing, NS_WP, "anchor");
    let holder = inline.or(anchor);
    let Some(holder) = holder else {
        rep.error("docx.drawing", "w:drawing has neither wp:inline nor wp:anchor", part);
        return;
    };
    let docpr = doc.child(holder, NS_WP, "docPr");
    if docpr.is_none() {
        rep.error("docx.drawing", "drawing lacks wp:docPr", part);
    } else if let Some(docpr) = docpr {
        let id = doc.attr_plain(docpr, "id").unwrap_or("");
        if id.is_empty() || id.parse::<i64>().ok().map(|v| v <= 0).unwrap_or(true) {
            rep.error("docx.docpr-id", format!("wp:docPr id {id:?} is not a positive integer"), part);
        }
        let descr = doc.attr_plain(docpr, "descr").unwrap_or("");
        if descr.trim().is_empty() {
            rep.warn("docx.alt-text", format!("wp:docPr {id} has no descr alt text"), part);
        }
    }
    let extent = doc.child(holder, NS_WP, "extent");
    let mut cx = 0i64;
    let mut cy = 0i64;
    match extent {
        None => rep.error("docx.extent", "drawing lacks wp:extent", part),
        Some(ext) => {
            cx = doc.attr_plain(ext, "cx").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
            cy = doc.attr_plain(ext, "cy").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
            if cx <= 0 || cy <= 0 {
                rep.error("docx.extent", format!("non-positive drawing extent {cx}x{cy}"), part);
            }
        }
    }
    let mut blips = doc.find_descendants(drawing, NS_A, "blip");
    blips.sort_unstable();
    if blips.is_empty() {
        rep.error("docx.drawing", "drawing contains no a:blip picture", part);
        return;
    }
    for blip in &blips {
        if let Some(rid) = doc.attr(*blip, NS_R, "embed") {
            if let Some(rel) = pkg.resolve_rel(part, rid) {
                let target = rel.resolved.clone();
                if is_own_media(&target, media) && own_mode {
                    rep.error(
                        "own.picture-only",
                        format!("equation picture /{target} is a plain drawing, not an embedded Formularly object"),
                        part,
                    );
                }
                if let Some(info) = media.get(&target) {
                    if let Some((mw, mh)) = info.dims {
                        if cx > 0 && cy > 0 && mh > 0.0 {
                            let ext_ratio = cx as f64 / cy as f64;
                            let img_ratio = mw / mh;
                            if (ext_ratio - img_ratio).abs() > 0.05 * ext_ratio {
                                rep.warn(
                                    "img.aspect",
                                    format!("drawing extent aspect {ext_ratio:.3} differs from image aspect {img_ratio:.3}"),
                                    &target,
                                );
                            }
                        }
                    }
                }
            }
        }
    }
    for svg in doc.find_descendants(drawing, NS_ASVG, "svgBlip") {
        if let Some(rid) = doc.attr(svg, NS_R, "embed") {
            if pkg.resolve_rel(part, rid).is_none() {
                rep.error("docx.svg-blip", format!("asvg:svgBlip r:embed {rid:?} is not in the part relationships"), part);
            }
        }
    }
}

// ---------------------------------------------------------------------------
// OMML structure
// ---------------------------------------------------------------------------

fn check_omml_unit(rep: &mut Report, doc: &XmlDoc, unit: usize, part: &str, pptx: bool) {
    let mut nodes = vec![unit];
    nodes.extend(doc.descendants(unit));
    for n in nodes {
        let ns = doc.nodes[n].ns.as_str();
        let ln = doc.nodes[n].local.as_str();
        if ns != NS_M {
            if pptx && ns == NS_W && matches!(ln, "rPr" | "r" | "t" | "pPr") {
                rep.error("omml.pptx-w-rpr", format!("PowerPoint math contains <w:{ln}>"), part);
            }
            continue;
        }
        if ln == "oMath" {
            if let Some(parent) = doc.nodes[n].parent {
                if doc.nodes[parent].ns == NS_M && doc.nodes[parent].local == "oMath" {
                    rep.error("omml.nested", "m:oMath is nested inside m:oMath", part);
                }
            }
            let inner = doc.children(n);
            if inner.is_empty() {
                rep.error("omml.empty", "m:oMath is empty", part);
            }
            for &c in inner {
                if doc.nodes[c].ns == NS_M && doc.nodes[c].local == "oMathPara" {
                    rep.error("omml.nested", "m:oMathPara is nested inside m:oMath", part);
                } else if doc.nodes[c].ns != NS_M {
                    let cns = doc.nodes[c].ns.as_str();
                    let cl = doc.nodes[c].local.as_str();
                    if (cns == NS_W || cns == NS_A) && matches!(cl, "rPr" | "r" | "t") {
                        continue;
                    }
                    if matches!(cl, "bookmarkStart" | "bookmarkEnd" | "proofErr") {
                        continue;
                    }
                    rep.warn("omml.foreign-child", format!("non-math child <{cl}> inside m:oMath"), part);
                }
            }
        } else if ln == "oMathPara" {
            let maths = doc.children_named(n, NS_M, "oMath");
            if maths.is_empty() {
                rep.error("omml.oMathPara", "m:oMathPara contains no m:oMath", part);
            } else if maths.len() > 1 {
                rep.warn("omml.oMathPara", format!("m:oMathPara contains {} m:oMath children", maths.len()), part);
            }
        }
        if let Some((_, slots)) = MATH_SLOTS.iter().find(|(name, _)| *name == ln) {
            for slot in *slots {
                let found = doc.children_named(n, NS_M, slot);
                if found.is_empty() {
                    rep.error("omml.slot", format!("m:{ln} is missing required slot m:{slot}"), part);
                } else if found.len() > 1 && !matches!(ln, "d" | "eqArr" | "m" | "mr") {
                    rep.warn("omml.slot", format!("m:{ln} has {} m:{slot} children", found.len()), part);
                }
            }
        }
        if ln == "m" && doc.children_named(n, NS_M, "mr").is_empty() {
            rep.error("omml.slot", "m:m matrix has no m:mr rows", part);
        }
        if ln == "r" {
            let ts = doc.children_named(n, NS_M, "t");
            if ts.is_empty() {
                rep.error("omml.run", "m:r has no m:t text", part);
            }
            for t in ts {
                let text = doc.direct_text(t);
                let preserve = doc.attr(t, NS_XML, "space") == Some("preserve");
                if text != text.trim() && !preserve {
                    rep.warn("omml.space", format!("m:t {text:?} has edge whitespace without xml:space='preserve'"), part);
                }
            }
            if pptx {
                if doc.child(n, NS_W, "rPr").is_some() {
                    rep.error("omml.pptx-w-rpr", "PowerPoint math run contains w:rPr; use a:rPr", part);
                }
                if doc.child(n, NS_A, "rPr").is_none() {
                    rep.warn("omml.pptx-arpr", "PowerPoint math run lacks a:rPr", part);
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// PPTX checks
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct PptxOleOutcome {
    id: String,
    obj: Option<ObjectInfo>,
    embedding: String,
    media: String,
    r_id: String,
}

#[allow(clippy::too_many_arguments)]
fn inspect_pptx_ole(
    rep: &mut Report,
    pkg: &Package,
    doc: &XmlDoc,
    part: &str,
    ole: usize,
    own_mode: bool,
    opts: &AuditOptions,
    media: &BTreeMap<String, MediaInfo>,
) -> Option<PptxOleOutcome> {
    let progid = doc
        .attr_plain(ole, "progId")
        .or_else(|| doc.attr_plain(ole, "progid"))
        .or_else(|| doc.attr_local(ole, "progId"))
        .unwrap_or("")
        .to_string();
    if !is_formularly_progid(&progid) {
        if !progid.is_empty() && !is_dsmt_progid(&progid) {
            rep.warn("own.unknown-ole", format!("unrecognised embedded OLE progId {progid:?}"), part);
        }
        return None;
    }
    rep.inc_stat("own_anchors", 1);
    if doc.child(ole, NS_P, "embed").is_none() {
        rep.error("own.pptx-embed", "p:oleObj has no <p:embed/> child", part);
    }
    let r_id = doc.attr(ole, NS_R, "id").unwrap_or("").to_string();
    let mut embedding = String::new();
    let mut obj: Option<ObjectInfo> = None;
    let mut id_from_name: Option<String> = None;
    match pkg.resolve_rel(part, &r_id) {
        Some(rel) if !rel.external => {
            embedding = rel.resolved.clone();
            if !embedding.starts_with("ppt/embeddings/") || !embedding.ends_with(".bin") {
                rep.error(
                    "own.embedding-path",
                    format!("embedded object /{embedding} is not a .bin part under ppt/embeddings/"),
                    &embedding,
                );
            }
            id_from_name = id_from_part_name(&embedding);
            if let Some(bytes) = pkg.parts.get(&embedding) {
                obj = audit_embedded_object(rep, &embedding, bytes);
            } else {
                rep.error("own.embedding-missing", format!("embedded object /{embedding} is missing"), part);
            }
        }
        Some(_) => rep.error("own.embedding-missing", "p:oleObj r:id is external; the object must be embedded", part),
        None => rep.error("own.embedding-missing", format!("p:oleObj r:id {r_id:?} is not in the slide relationships"), part),
    }
    let mut media_part = String::new();
    if let Some(pic) = doc.child(ole, NS_P, "pic") {
        let blips = doc.find_descendants(pic, NS_A, "blip");
        if let Some(&blip) = blips.first() {
            if let Some(rid) = doc.attr(blip, NS_R, "embed") {
                match pkg.resolve_rel(part, rid) {
                    Some(rel) if !rel.external => {
                        media_part = rel.resolved.clone();
                        if !media_part.starts_with("ppt/media/") {
                            rep.error("own.picture-missing", format!("equation picture /{media_part} is not under ppt/media/"), part);
                        }
                        let vector = media_is_vector(media, &media_part);
                        if !vector {
                            if opts.require_vector && own_mode {
                                rep.error(
                                    "own.raster-media",
                                    format!("equation picture /{media_part} is raster; use EMF or WMF so it stays sharp"),
                                    &media_part,
                                );
                            } else {
                                rep.warn(
                                    "own.raster-media",
                                    format!("equation picture /{media_part} is raster; EMF or WMF keeps it sharp"),
                                    &media_part,
                                );
                            }
                        }
                        if pkg.parts.contains_key(&media_part) && id_from_part_name(&media_part).is_none() {
                            rep.warn(
                                "own.part-name",
                                format!("equation picture /{media_part} is not named eqe_<id>.<ext>"),
                                &media_part,
                            );
                        }
                    }
                    Some(_) => rep.error("own.picture-missing", "picture fallback relationship is external", part),
                    None => rep.error(
                        "own.picture-missing",
                        format!("fallback a:blip r:embed {rid:?} is not in the slide relationships"),
                        part,
                    ),
                }
            } else {
                rep.error("own.picture-missing", "fallback a:blip has no r:embed", part);
            }
        } else {
            rep.error("own.picture-missing", "fallback p:pic has no a:blip", part);
        }
    }
    let id = obj
        .as_ref()
        .map(|o| o.id.clone())
        .or_else(|| id_from_name.clone())
        .unwrap_or_default();
    if let (Some(info), Some(named)) = (&obj, &id_from_name) {
        if &info.id != named {
            rep.error(
                "own.payload-id",
                format!("embedded object payload id {:?} differs from part name id {named:?}", info.id),
                &embedding,
            );
        }
    }
    if let Some(info) = &obj {
        if let Some(media_id) = id_from_part_name(&media_part) {
            if media_id != info.id {
                rep.error(
                    "own.payload-id",
                    format!("picture part id {media_id:?} differs from payload id {:?}", info.id),
                    &media_part,
                );
            }
        }
        if let Some(media_info) = media.get(&media_part) {
            if let Some(mid) = &media_info.picture_payload_id {
                if mid != &info.id {
                    rep.error(
                        "media.payload-id",
                        format!("picture comment payload id {mid:?} differs from embedded payload id {:?}", info.id),
                        &media_part,
                    );
                }
            }
            if let (Some(word), Some(b)) = (media_info.comments.baseline_16, info.baseline_pt) {
                let expected = (b * 16.0).round() as u16;
                if word != expected {
                    rep.warn("media.baseline-mismatch", format!("picture comment baseline {word}/16 pt differs from payload baseline {b} pt"), &media_part);
                }
            }
            if let (Some(expected), Some(bytes)) = (&info.preview_sha256, pkg.parts.get(&media_part)) {
                if &sha256_hex(bytes) != expected {
                    rep.warn("media.preview-differs", "picture part differs from the object's Formularly Preview stream", &media_part);
                }
            }
            if let (Some((mw, mh)), Some(w), Some(h)) = (media_info.dims, info.width_pt, info.height_pt) {
                if (mw - w).abs() > (w * 0.05).max(0.5) || (mh - h).abs() > (h * 0.05).max(0.5) {
                    rep.warn(
                        "media.size-mismatch",
                        format!("picture {mw:.2}x{mh:.2} pt differs from payload {w}x{h} pt"),
                        &media_part,
                    );
                }
            }
        }
    }
    Some(PptxOleOutcome { id, obj, embedding, media: media_part, r_id })
}

fn check_pptx_fallback_picture(
    rep: &mut Report,
    pkg: &Package,
    doc: &XmlDoc,
    slide: &str,
    fb_ole: usize,
    own_mode: bool,
    opts: &AuditOptions,
    media: &BTreeMap<String, MediaInfo>,
) -> String {
    let Some(pic) = doc.child(fb_ole, NS_P, "pic") else {
        rep.error("own.picture-missing", "fallback p:oleObj has no p:pic picture", slide);
        return String::new();
    };
    let blips = doc.find_descendants(pic, NS_A, "blip");
    let Some(&blip) = blips.first() else {
        rep.error("own.picture-missing", "fallback p:pic has no a:blip", slide);
        return String::new();
    };
    let Some(rid) = doc.attr(blip, NS_R, "embed") else {
        rep.error("own.picture-missing", "fallback a:blip has no r:embed", slide);
        return String::new();
    };
    let Some(rel) = pkg.resolve_rel(slide, rid) else {
        rep.error(
            "own.picture-missing",
            format!("fallback a:blip r:embed {rid:?} is not in the slide relationships"),
            slide,
        );
        return String::new();
    };
    if rel.external {
        rep.error("own.picture-missing", "picture fallback relationship is external", slide);
        return String::new();
    }
    let media_part = rel.resolved.clone();
    if !media_part.starts_with("ppt/media/") {
        rep.error("own.picture-missing", format!("equation picture /{media_part} is not under ppt/media/"), slide);
    }
    if !media_is_vector(media, &media_part) {
        if opts.require_vector && own_mode {
            rep.error(
                "own.raster-media",
                format!("equation picture /{media_part} is raster; use EMF or WMF so it stays sharp"),
                &media_part,
            );
        } else {
            rep.warn(
                "own.raster-media",
                format!("equation picture /{media_part} is raster; EMF or WMF keeps it sharp"),
                &media_part,
            );
        }
    }
    if pkg.parts.contains_key(&media_part) && id_from_part_name(&media_part).is_none() {
        rep.warn(
            "own.part-name",
            format!("equation picture /{media_part} is not named eqe_<id>.<ext>"),
            &media_part,
        );
    }
    media_part
}

fn check_pptx(
    rep: &mut Report,
    pkg: &Package,
    opts: &AuditOptions,
    own_mode: bool,
    media: &BTreeMap<String, MediaInfo>,
) -> Vec<AnchorRecord> {
    let main = main_part_for(pkg, "ppt/presentation.xml");
    rep.set_stat("main_part", main.clone());
    let Some(pres) = pkg.xml.get(&main) else {
        rep.error("pptx.main", format!("presentation part /{main} is missing or not well-formed"), &main);
        return Vec::new();
    };
    let proot = pres.root();
    if !pres.is(proot, NS_P, "presentation") {
        rep.error("pptx.root", "presentation root is not p:presentation", &main);
    }
    check_alternate_content(rep, pres, &main);
    check_ignorable(rep, pres, &main);

    // Slide size
    let mut slide_w: i64 = 9144000;
    let mut slide_h: i64 = 6858000;
    match pres.child(proot, NS_P, "sldSz") {
        Some(sz) => {
            slide_w = pres.attr_plain(sz, "cx").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
            slide_h = pres.attr_plain(sz, "cy").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
            if slide_w <= 0 || slide_h <= 0 {
                rep.error("pptx.slide-size", "p:sldSz has non-positive or non-integer dimensions", &main);
            }
        }
        None => rep.warn("pptx.slide-size", "presentation has no p:sldSz", &main),
    }
    rep.set_stat("slide_width_emu", slide_w);
    rep.set_stat("slide_height_emu", slide_h);

    // Slide order
    let mut slides: Vec<String> = Vec::new();
    let mut seen_slide_ids: BTreeSet<String> = BTreeSet::new();
    match pres.child(proot, NS_P, "sldIdLst") {
        None => rep.warn("pptx.slides", "presentation has no p:sldIdLst", &main),
        Some(lst) => {
            for sld in pres.children_named(lst, NS_P, "sldId") {
                let sid = pres.attr_plain(sld, "id").unwrap_or("").to_string();
                if !seen_slide_ids.insert(sid.clone()) {
                    rep.error("pptx.slide-id", format!("duplicate slide id {sid:?}"), &main);
                }
                let rid = pres.attr(sld, NS_R, "id").unwrap_or("");
                match pkg.resolve_rel(&main, rid) {
                    None => {
                        rep.error("pptx.slide-rel", format!("slide id {sid} references missing relationship {rid:?}"), &main);
                    }
                    Some(rel) => {
                        if !pkg.parts.contains_key(&rel.resolved) {
                            rep.error("pptx.slide-missing", format!("slide part /{} does not exist", rel.resolved), &main);
                        } else {
                            slides.push(rel.resolved.clone());
                        }
                    }
                }
            }
        }
    }
    for part in pkg.parts.keys() {
        let base = part.rsplit('/').next().unwrap_or(part);
        let is_slide = part.starts_with("ppt/slides/slide")
            && part.ends_with(".xml")
            && base[5..base.len() - 4].chars().all(|c| c.is_ascii_digit());
        if is_slide && !slides.contains(part) {
            rep.warn("pptx.slide-orphan", format!("slide part /{part} is not listed in p:sldIdLst"), part);
        }
    }
    rep.set_stat("slide_count", slides.len() as i64);

    // Presentation-level custom XML references
    let used_ids: BTreeSet<String> = pres
        .nodes
        .iter()
        .flat_map(|n| n.attrs.iter())
        .filter(|(ns, _, v)| ns == NS_R && !v.is_empty())
        .map(|(_, _, v)| v.clone())
        .collect();
    if let Some(rels) = pkg.rels_of(&main) {
        for (rid, rel) in rels {
            if rel.rel_type == REL_CUSTOM_XML && !used_ids.contains(rid) {
                rep.warn("pptx.custdata", format!("presentation customXml relationship {rid} is not referenced from p:custDataLst"), &main);
            }
        }
    }

    let mut anchors: Vec<AnchorRecord> = Vec::new();
    let mut omath_total = 0i64;
    let mut a14m_total = 0i64;
    let mut tag_lists = 0i64;
    let mut numbered_values: Vec<i64> = Vec::new();
    let mut off_centre = 0i64;

    for slide in &slides {
        let Some(doc) = pkg.xml.get(slide) else {
            rep.error("pptx.slide", format!("slide /{slide} is missing or not well-formed"), slide);
            continue;
        };
        let root = doc.root();
        if !doc.is(root, NS_P, "sld") {
            rep.error("pptx.slide-root", "slide root is not p:sld", slide);
        }
        check_alternate_content(rep, doc, slide);
        check_ignorable(rep, doc, slide);
        let tree = doc
            .child(root, NS_P, "cSld")
            .and_then(|csld| doc.child(csld, NS_P, "spTree"))
            .or_else(|| doc.find_descendants(root, NS_P, "spTree").first().copied());
        let Some(tree) = tree else {
            rep.error("pptx.spTree", "slide has no p:spTree", slide);
            continue;
        };

        // Shape ids and names
        let mut shape_ids: BTreeMap<String, String> = BTreeMap::new();
        let mut shapes = 0i64;
        for n in doc.descendants(tree) {
            let node = &doc.nodes[n];
            if node.ns == NS_P && node.local == "cNvPr" && !doc.has_ancestor(n, NS_MC, "Fallback") {
                let sid = doc.attr_plain(n, "id").unwrap_or("").to_string();
                let name = doc.attr_plain(n, "name").unwrap_or("").to_string();
                if sid.is_empty() || sid.parse::<i64>().ok().map(|v| v <= 0).unwrap_or(true) {
                    rep.error("pptx.shape-id", format!("p:cNvPr id {sid:?} is not a positive integer"), slide);
                } else if let Some(prev) = shape_ids.get(&sid) {
                    rep.error("pptx.shape-id", format!("duplicate shape id {sid} ({name:?} and {prev:?})"), slide);
                } else {
                    shape_ids.insert(sid.clone(), name.clone());
                }
                let parent_is_grp = doc
                    .nodes[n]
                    .parent
                    .map(|p| doc.is(p, NS_P, "nvGrpSpPr"))
                    .unwrap_or(false);
                if name.is_empty() && !parent_is_grp {
                    rep.warn("pptx.shape-name", format!("shape id {sid} has an empty name"), slide);
                }
            }
            if node.ns == NS_P
                && matches!(node.local.as_str(), "sp" | "pic" | "graphicFrame" | "cxnSp" | "grpSp")
                && !doc.has_ancestor(n, NS_MC, "Fallback")
            {
                shapes += 1;
            }
        }
        rep.inc_stat("shapes", shapes);

        // OMML wrappers and units
        let mut slide_math = 0i64;
        for n in 0..doc.nodes.len() {
            let node = &doc.nodes[n];
            if node.ns == NS_M && node.local == "oMath" {
                slide_math += 1;
                if !doc.has_ancestor(n, NS_A14, "m") {
                    rep.error("pptx.math-outside-a14", "m:oMath appears outside a14:m on a slide", slide);
                }
            }
            if node.ns == NS_M && node.local == "oMathPara" && !doc.has_ancestor(n, NS_A14, "m") {
                rep.error("pptx.math-outside-a14", "m:oMathPara appears outside a14:m on a slide", slide);
            }
        }
        for n in doc.find_descendants(root, NS_A14, "m") {
            a14m_total += 1;
            let maths = doc.find_descendants(n, NS_M, "oMath");
            let paras = doc.find_descendants(n, NS_M, "oMathPara");
            if maths.is_empty() {
                rep.error("pptx.a14m", "a14:m contains no m:oMath", slide);
            }
            if paras.len() > 1 {
                rep.warn("pptx.a14m", format!("a14:m contains {} m:oMathPara elements", paras.len()), slide);
            }
            for para in paras {
                if doc.nodes[para].parent != Some(n) {
                    rep.warn("pptx.a14m", "m:oMathPara is not a direct child of a14:m", slide);
                }
            }
            for mr in doc.find_descendants(n, NS_M, "r") {
                if doc.child(mr, NS_W, "rPr").is_some() {
                    rep.error("pptx.math-run", "PowerPoint math run contains w:rPr; expected a:rPr", slide);
                }
            }
        }
        let mut units: Vec<usize> = Vec::new();
        for n in 0..doc.nodes.len() {
            let node = &doc.nodes[n];
            if node.ns == NS_M && node.local == "oMathPara" {
                units.push(n);
            } else if node.ns == NS_M && node.local == "oMath" {
                let parent_in_para = node
                    .parent
                    .map(|p| doc.nodes[p].ns == NS_M && doc.nodes[p].local == "oMathPara")
                    .unwrap_or(false);
                if !parent_in_para {
                    units.push(n);
                }
            }
        }
        for unit in units {
            check_omml_unit(rep, doc, unit, slide, true);
        }
        omath_total += slide_math;

        // Own OLE equations
        let graphic_datas = doc
            .find_descendants(root, NS_A, "graphicData")
            .into_iter()
            .filter(|&g| doc.attr_plain(g, "uri") == Some(OBJ_INFO_URI))
            .collect::<Vec<_>>();
        let mut slide_anchor_ids: BTreeSet<String> = BTreeSet::new();
        let mut slide_numbers: Vec<i64> = Vec::new();
        for gd in graphic_datas {
            let Some(frame) = doc.ancestor(gd, NS_P, "graphicFrame") else {
                rep.error("own.pptx-frame", "OLE graphicData is not inside p:graphicFrame", slide);
                continue;
            };
            let mut x = 0i64;
            let mut _y = 0i64;
            let mut cx = 0i64;
            let mut cy = 0i64;
            if let Some(xfrm) = doc.child(frame, NS_P, "xfrm") {
                if let Some(off) = doc.child(xfrm, NS_A, "off") {
                    x = doc.attr_plain(off, "x").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
                    _y = doc.attr_plain(off, "y").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
                }
                if let Some(ext) = doc.child(xfrm, NS_A, "ext") {
                    cx = doc.attr_plain(ext, "cx").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
                    cy = doc.attr_plain(ext, "cy").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
                    if cx <= 0 || cy <= 0 {
                        rep.error("pptx.extent", format!("graphicFrame extent {cx}x{cy} is non-positive"), slide);
                    }
                } else {
                    rep.error("pptx.extent", "graphicFrame xfrm has no a:ext", slide);
                }
            } else {
                rep.error("pptx.extent", "graphicFrame has no p:xfrm", slide);
            }
            if let Some(nv) = doc.child(frame, NS_P, "nvGraphicFramePr") {
                if let Some(cnv) = doc.child(nv, NS_P, "cNvPr") {
                    let name = doc.attr_plain(cnv, "name").unwrap_or("");
                    let descr = doc.attr_plain(cnv, "descr").unwrap_or("");
                    if descr.trim().is_empty() {
                        rep.warn("own.alt-text", format!("equation shape {name:?} has no descr alt text"), slide);
                    }
                }
            }
            let Some(ac) = doc.child(gd, NS_MC, "AlternateContent") else {
                rep.error("own.pptx-mce", "OLE graphicData has no mc:AlternateContent", slide);
                continue;
            };
            let choice = doc.child(ac, NS_MC, "Choice");
            let fallback = doc.child(ac, NS_MC, "Fallback");
            let choice_ole = choice
                .and_then(|c| doc.find_descendants(c, NS_P, "oleObj").first().copied().or_else(|| doc.child(c, NS_P, "oleObj")));
            let fallback_ole = fallback
                .and_then(|f| doc.find_descendants(f, NS_P, "oleObj").first().copied().or_else(|| doc.child(f, NS_P, "oleObj")));
            let Some(choice_ole) = choice_ole else {
                rep.error("own.pptx-mce", "mc:Choice has no p:oleObj", slide);
                continue;
            };
            if let Some(choice) = choice {
                let req = doc.attr_plain(choice, "Requires").unwrap_or("");
                if !req.split_whitespace().any(|t| t == "v") {
                    rep.warn("mce.requires", format!("OLE mc:Choice Requires={req:?} does not list the VML namespace prefix v"), slide);
                }
            }
            let outcome = inspect_pptx_ole(rep, pkg, doc, slide, choice_ole, own_mode, opts, media);
            let mut fallback_media = String::new();
            if let Some(fb_ole) = fallback_ole {
                let fb_progid = doc
                    .attr_plain(fb_ole, "progId")
                    .or_else(|| doc.attr_plain(fb_ole, "progid"))
                    .unwrap_or("");
                if is_formularly_progid(fb_progid) {
                    if doc.child(fb_ole, NS_P, "embed").is_none() {
                        rep.error("own.pptx-embed", "fallback p:oleObj has no <p:embed/> child", slide);
                    }
                    let fb_rid = doc.attr(fb_ole, NS_R, "id").unwrap_or("");
                    if let Some(out) = &outcome {
                        if !out.r_id.is_empty() && fb_rid != out.r_id {
                            rep.warn(
                                "own.pptx-mce",
                                format!("Choice and Fallback p:oleObj reference different relationships ({:?} vs {fb_rid:?})", out.r_id),
                                slide,
                            );
                        }
                    }
                    fallback_media = check_pptx_fallback_picture(rep, pkg, doc, slide, fb_ole, own_mode, opts, media);
                } else if !fb_progid.is_empty() && !is_dsmt_progid(fb_progid) {
                    rep.warn("own.unknown-ole", format!("unrecognised fallback p:oleObj progId {fb_progid:?}"), slide);
                }
            } else {
                rep.error("own.pptx-mce", "mc:Fallback has no p:oleObj", slide);
            }
            let Some(mut out) = outcome else { continue };
            if out.media.is_empty() {
                out.media = fallback_media;
            }
            // Media agreement with the embedded payload
            if let (Some(info), Some(media_info)) = (&out.obj, media.get(&out.media)) {
                if let Some(mid) = &media_info.picture_payload_id {
                    if mid != &info.id {
                        rep.error(
                            "media.payload-id",
                            format!("picture comment payload id {mid:?} differs from embedded payload id {:?}", info.id),
                            &out.media,
                        );
                    }
                }
                if let (Some(word), Some(b)) = (media_info.comments.baseline_16, info.baseline_pt) {
                    let expected = (b * 16.0).round() as u16;
                    if word != expected {
                        rep.warn(
                            "media.baseline-mismatch",
                            format!("picture comment baseline {word}/16 pt differs from payload baseline {b} pt"),
                            &out.media,
                        );
                    }
                }
                if let (Some(expected), Some(bytes)) = (&info.preview_sha256, pkg.parts.get(&out.media)) {
                    if &sha256_hex(bytes) != expected {
                        rep.warn("media.preview-differs", "picture part differs from the object's Formularly Preview stream", &out.media);
                    }
                }
                if let (Some((mw, mh)), Some(w), Some(h)) = (media_info.dims, info.width_pt, info.height_pt) {
                    if (mw - w).abs() > (w * 0.05).max(0.5) || (mh - h).abs() > (h * 0.05).max(0.5) {
                        rep.warn(
                            "media.size-mismatch",
                            format!("picture {mw:.2}x{mh:.2} pt differs from payload {w}x{h} pt"),
                            &out.media,
                        );
                    }
                }
                if let Some((mw, mh)) = media_info.dims {
                    if cx > 0 && cy > 0 && mh > 0.0 {
                        let ext_ratio = cx as f64 / cy as f64;
                        let img_ratio = mw / mh;
                        if (ext_ratio - img_ratio).abs() > 0.05 * ext_ratio {
                            rep.warn(
                                "img.aspect",
                                format!("frame extent aspect {ext_ratio:.3} differs from picture aspect {img_ratio:.3}"),
                                &out.media,
                            );
                        }
                    }
                }
            }
            if out.media.is_empty() {
                rep.error("own.picture-missing", "equation frame has no fallback picture media", slide);
            }
            // imgW / imgH
            let img_w = doc.attr_plain(choice_ole, "imgW").and_then(|s| s.parse::<i64>().ok());
            let img_h = doc.attr_plain(choice_ole, "imgH").and_then(|s| s.parse::<i64>().ok());
            match (img_w, img_h) {
                (Some(w), Some(h)) if w > 0 && h > 0 => {
                    if cx > 0 && cy > 0 && (w as f64 / h as f64 - cx as f64 / cy as f64).abs() > 0.05 * (cx as f64 / cy as f64) {
                        rep.warn("img.aspect", format!("p:oleObj imgW/imgH {w}x{h} differs from frame extent {cx}x{cy}"), slide);
                    }
                }
                _ => rep.warn("own.ole-attributes", "p:oleObj lacks positive imgW/imgH attributes", slide),
            }
            if slide_w > 0 && cx > 0 {
                let centre = x + cx / 2;
                if (centre - slide_w / 2).abs() > opts.centre_tolerance_emu {
                    off_centre += 1;
                    rep.warn(
                        "pptx.centre",
                        format!("equation frame centre {centre} EMU differs from slide centre {} EMU", slide_w / 2),
                        slide,
                    );
                }
            }
            if !out.id.is_empty() {
                slide_anchor_ids.insert(out.id.clone());
            }
            anchors.push(AnchorRecord {
                part: slide.clone(),
                id: out.id.clone(),
                rev: out.obj.as_ref().map(|o| o.rev),
                kind: out.obj.as_ref().map(|o| o.kind.clone()).unwrap_or_else(|| "display".to_string()),
                numbered: false,
                width_pt: out.obj.as_ref().and_then(|o| o.width_pt),
                height_pt: out.obj.as_ref().and_then(|o| o.height_pt),
                baseline_pt: out.obj.as_ref().and_then(|o| o.baseline_pt),
                media_part: out.media.clone(),
                embedding_part: out.embedding.clone(),
            });
        }

        // Plain pictures that carry an own equation are not OLE objects
        for pic in doc.find_descendants(root, NS_P, "pic") {
            if doc.has_ancestor(pic, NS_P, "oleObj") {
                continue;
            }
            for blip in doc.find_descendants(pic, NS_A, "blip") {
                if let Some(rid) = doc.attr(blip, NS_R, "embed") {
                    if let Some(rel) = pkg.resolve_rel(slide, rid) {
                        if is_own_media(&rel.resolved, media) && own_mode {
                            rep.error(
                                "own.picture-only",
                                format!("equation picture /{} is a plain picture, not an embedded Formularly object", rel.resolved),
                                slide,
                            );
                        }
                    }
                }
            }
            if let Some(xfrm) = doc
                .child(pic, NS_P, "spPr")
                .and_then(|sppr| doc.child(sppr, NS_A, "xfrm"))
            {
                if let Some(ext) = doc.child(xfrm, NS_A, "ext") {
                    let cx = doc.attr_plain(ext, "cx").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
                    let cy = doc.attr_plain(ext, "cy").and_then(|s| s.parse::<i64>().ok()).unwrap_or(0);
                    if cx <= 0 || cy <= 0 {
                        rep.error("pptx.extent", format!("picture extent {cx}x{cy} is non-positive"), slide);
                    }
                }
            }
        }

        // Tags
        for tags_ref in doc.find_descendants(root, NS_P, "tags") {
            let rid = doc.attr(tags_ref, NS_R, "id").unwrap_or("");
            let Some(rel) = pkg.resolve_rel(slide, rid) else {
                rep.error("pptx.tags", format!("p:tags r:id={rid:?} is not in the slide relationships"), slide);
                continue;
            };
            let tpart = rel.resolved.clone();
            let Some(tdoc) = pkg.xml.get(&tpart) else {
                rep.error("pptx.tags", format!("relationship {rid} does not point at a p:tagLst part"), slide);
                continue;
            };
            let troot = tdoc.root();
            if !tdoc.is(troot, NS_P, "tagLst") {
                rep.error("pptx.tags", format!("relationship {rid} points at a part that is not p:tagLst"), slide);
                continue;
            }
            tag_lists += 1;
            let tags = tdoc.children_named(troot, NS_P, "tag");
            if tags.is_empty() {
                rep.warn("pptx.tags", format!("tag list /{tpart} is empty"), &tpart);
            }
            for tag in tags {
                let name = tdoc.attr_plain(tag, "name").unwrap_or("");
                let val = tdoc.attr_plain(tag, "val").unwrap_or("");
                if name == "FEQ_ID" {
                    if !slide_anchor_ids.contains(val) {
                        rep.error("pptx.tag-id", format!("FEQ_ID tag {val:?} does not match an equation on the slide"), &tpart);
                    }
                } else if matches!(name, "MEQ_EQUATION" | "eqe.id") {
                    rep.warn("pptx.legacy-tag", format!("legacy equation tag {name}={val:?}"), &tpart);
                    if is_valid_id(val) && !anchors.iter().any(|a| a.id == val && a.part == *slide) {
                        anchors.push(AnchorRecord { part: slide.clone(), id: val.to_string(), ..AnchorRecord::default() });
                    }
                }
            }
        }

        // Equation number text boxes
        for sp in doc.find_descendants(root, NS_P, "sp") {
            if doc.has_ancestor(sp, NS_P, "oleObj") || doc.has_ancestor(sp, NS_MC, "Fallback") {
                continue;
            }
            let placeholder_type = doc
                .child(sp, NS_P, "nvSpPr")
                .and_then(|nv| doc.child(nv, NS_P, "nvPr"))
                .and_then(|nvpr| doc.child(nvpr, NS_P, "ph"))
                .and_then(|ph| doc.attr_plain(ph, "type"))
                .unwrap_or("");
            if placeholder_type == "sldNum" {
                continue;
            }
            let mut text = String::new();
            for t in doc.find_descendants(sp, NS_A, "t") {
                text.push_str(doc.direct_text(t));
            }
            let text = text.trim().to_string();
            if text.is_empty() {
                continue;
            }
            let name = doc
                .child(sp, NS_P, "nvSpPr")
                .and_then(|nv| doc.child(nv, NS_P, "cNvPr"))
                .and_then(|cnv| doc.attr_plain(cnv, "name"))
                .unwrap_or("")
                .to_lowercase();
            let bare_digits = !text.is_empty() && text.bytes().all(|b| b.is_ascii_digit());
            if bare_digits && (name.contains("number") || name.contains("eq")) {
                rep.error("pptx.number-format", format!("equation number text {text:?} lacks parentheses; expected (N)"), slide);
                if let Ok(v) = text.parse::<i64>() {
                    slide_numbers.push(v);
                }
                continue;
            }
            let parenthesised = text.starts_with('(') && text.ends_with(')') && {
                let inner = text[1..text.len() - 1].trim();
                !inner.is_empty()
                    && inner
                        .bytes()
                        .all(|b| b.is_ascii_digit() || b == b'.' || b == b'-')
            };
            if parenthesised {
                let inner = text[1..text.len() - 1].trim();
                let last = inner
                    .rsplit(|c: char| !c.is_ascii_digit())
                    .next()
                    .unwrap_or("");
                if let Ok(v) = last.parse::<i64>() {
                    slide_numbers.push(v);
                }
            }
        }
        numbered_values.extend(slide_numbers);
    }

    rep.set_stat("a14_m_count", a14m_total);
    rep.set_stat("oMath_count", omath_total);
    rep.set_stat("tag_lists", tag_lists);
    rep.set_stat("off_centre_equations", off_centre);
    rep.set_stat("numbered_values", json!(numbered_values));
    if !numbered_values.is_empty() {
        let sequential = numbered_values.iter().enumerate().all(|(i, v)| *v == (i as i64) + 1);
        if !sequential {
            rep.warn("pptx.numbering", format!("equation numbers are not sequential: {numbered_values:?}"), "");
        }
    }
    if own_mode && omath_total > 0 && !opts.allow_omml {
        rep.error(
            "own.omml-present",
            format!("presentation contains {omath_total} OMML equation unit(s); PowerPoint would open its equation editor"),
            &slides.first().cloned().unwrap_or_else(|| main.clone()),
        );
    }
    rep.set_stat("equation_anchors", anchors.len() as i64);
    anchors
}

// ---------------------------------------------------------------------------
// DSMT artefacts and public entry points
// ---------------------------------------------------------------------------

fn contains_marker(data: &[u8], marker: &[u8]) -> bool {
    data.windows(marker.len()).any(|w| w == marker)
}

fn scan_mtef(rep: &mut Report, pkg: &Package, options: &AuditOptions) {
    let mut hits: BTreeSet<String> = BTreeSet::new();
    for (name, data) in &pkg.parts {
        let lower = name.to_lowercase();
        let candidate = lower.ends_with(".tdl")
            || lower.contains("/embeddings/")
            || lower.ends_with(".wmf")
            || lower.ends_with(".emf")
            || lower.ends_with(".bin");
        if !candidate {
            continue;
        }
        if DSMT_MARKERS.iter().any(|m| contains_marker(data, m)) {
            hits.insert(name.clone());
        } else if lower.contains("/embeddings/") || lower.ends_with(".tdl") {
            // Any non-Formularly embedding or translator file is suspicious in
            // an own-equation package only when it carries DSMT markers;
            // the anchor checks cover an unrelated OLE object instead.
        }
    }
    for (name, doc) in &pkg.xml {
        for n in 0..doc.nodes.len() {
            for (_, alocal, val) in &doc.nodes[n].attrs {
                if (alocal == "ProgID" || alocal == "progId")
                    && !val.is_empty()
                    && (val.contains("Equation.") || val.contains("DSMT"))
                {
                    hits.insert(format!("{name}:{}({val})", doc.nodes[n].local));
                }
            }
        }
    }
    rep.set_stat("mtef_artifacts", hits.len() as i64);
    for hit in hits {
        if options.allow_mtef {
            rep.info("mtef.artifact", format!("foreign equation artefact present: {hit}"), &hit);
        } else {
            rep.error("mtef.artifact", format!("foreign equation artefact present: {hit}"), &hit);
        }
    }
}

/// Audit one `.docx` or `.pptx` package held in memory.
pub fn audit_package_bytes(label: &str, data: &[u8], options: &AuditOptions) -> Report {
    let mut rep = Report::new(label);
    let lower = label.to_lowercase();
    let mut kind = if lower.ends_with(".docx") {
        "docx".to_string()
    } else if lower.ends_with(".pptx") {
        "pptx".to_string()
    } else {
        String::new()
    };
    let Some(pkg) = load_package(&mut rep, data) else {
        rep.kind = kind;
        rep.profile = options.profile.as_str().to_string();
        return rep;
    };
    if kind.is_empty() {
        if pkg.parts.contains_key("word/document.xml") {
            kind = "docx".to_string();
        } else if pkg.parts.contains_key("ppt/presentation.xml") {
            kind = "pptx".to_string();
        }
    }
    rep.kind = kind.clone();
    if kind != "docx" && kind != "pptx" {
        rep.error("package.kind", "archive is neither a .docx nor a .pptx package", "");
        rep.profile = options.profile.as_str().to_string();
        return rep;
    }
    let media = inspect_media(&mut rep, &pkg);
    let has_own = detect_own_anchor(&pkg);
    let omath = count_omml(&pkg);
    let effective = match options.profile {
        Profile::Auto => {
            if has_own {
                "own"
            } else if omath > 0 {
                "legacy"
            } else {
                "empty"
            }
        }
        Profile::Own => "own",
        Profile::Legacy => "legacy",
    };
    rep.profile = effective.to_string();
    let own_mode = effective == "own";
    let anchors = if kind == "docx" {
        check_docx(&mut rep, &pkg, options, own_mode, &media)
    } else {
        check_pptx(&mut rep, &pkg, options, own_mode, &media)
    };
    let host_part = main_part_for(
        &pkg,
        if kind == "docx" { "word/document.xml" } else { "ppt/presentation.xml" },
    );
    audit_custom_xml(&mut rep, &pkg, &anchors, own_mode, options, &host_part);
    scan_mtef(&mut rep, &pkg, options);
    if own_mode && anchors.is_empty() && !options.allow_empty {
        rep.error("own.no-equations", "own-equation package contains no equation anchor", "");
    }
    rep.set_stat("equation_anchors", anchors.len() as i64);
    rep.set_stat(
        "own_ole_objects",
        anchors.iter().filter(|a| !a.embedding_part.is_empty()).count() as i64,
    );
    rep
}

/// Audit one `.docx` or `.pptx` file on disk.
pub fn audit_path(path: &Path, options: &AuditOptions) -> Report {
    let label = path.display().to_string();
    match std::fs::read(path) {
        Ok(data) => audit_package_bytes(&label, &data, options),
        Err(err) => {
            let mut rep = Report::new(label);
            rep.error("file.read", format!("cannot read file: {err}"), "");
            rep
        }
    }
}

fn walk_tree(
    dir: &Path,
    base: &Path,
    delivery: bool,
    excluded: &[String],
    out: &mut Vec<(String, std::path::PathBuf)>,
    rep: &mut Report,
) {
    let entries = match std::fs::read_dir(dir) {
        Ok(e) => e,
        Err(err) => {
            rep.warn("tree.read", format!("cannot read directory {}: {err}", dir.display()), "");
            return;
        }
    };
    let mut items: Vec<_> = entries.filter_map(|e| e.ok()).collect();
    items.sort_by_key(|e| e.file_name());
    for entry in items {
        let path = entry.path();
        let file_name = entry.file_name().to_string_lossy().into_owned();
        let rel = path
            .strip_prefix(base)
            .map(|p| p.to_string_lossy().replace('\\', "/"))
            .unwrap_or_else(|_| file_name.clone());
        if path.is_dir() {
            let hidden_dir = file_name.starts_with('.')
                && !ALLOWED_HIDDEN_DIRS.contains(&file_name.as_str());
            let excluded_dir = FORBIDDEN_DIRS.contains(&file_name.as_str())
                || hidden_dir
                || excluded.iter().any(|name| name == &file_name);
            if excluded_dir {
                if delivery {
                    rep.error("delivery.excluded-dir", format!("excluded directory present: {file_name}/"), &rel);
                    let mut dirs = rep
                        .stats
                        .get("excluded_dirs")
                        .and_then(|v| v.as_array())
                        .cloned()
                        .unwrap_or_default();
                    if !dirs.iter().any(|v| v.as_str() == Some(file_name.as_str())) {
                        dirs.push(json!(file_name));
                    }
                    rep.set_stat("excluded_dirs", dirs);
                }
                continue;
            }
            walk_tree(&path, base, delivery, excluded, out, rep);
            continue;
        }
        rep.inc_stat("files", 1);
        let lower = file_name.to_lowercase();
        if lower == ".ds_store" || lower.ends_with(".pyc") || lower.ends_with(".pyo") || file_name.starts_with("~$") {
            rep.warn("tree.cache", format!("cache/temporary file present: {rel}"), &rel);
        }
        let mtef_file = FOREIGN_FILE_PATTERNS.iter().any(|pat| lower.contains(pat))
            || lower.ends_with(".wll")
            || lower.ends_with(".tdl");
        if mtef_file {
            rep.error("mtef.file", format!("foreign equation program or translator file present: {rel}"), &rel);
            rep.inc_stat("mtef_files", 1);
        }
        if lower.ends_with(".docx") || lower.ends_with(".pptx") {
            out.push((rel, path));
        }
    }
}

/// Scan a directory tree: the first report describes the tree, followed by one
/// report per `.docx`/`.pptx` file found.
pub fn audit_tree(target: &Path, options: &AuditOptions, delivery: bool) -> Vec<Report> {
    let mut tree_rep = Report::new(target.display().to_string());
    tree_rep.kind = "tree".to_string();
    tree_rep.set_stat("files", 0i64);
    let mut files: Vec<(String, std::path::PathBuf)> = Vec::new();
    walk_tree(target, target, delivery, &options.excluded_dirs, &mut files, &mut tree_rep);
    let mut reports = vec![tree_rep];
    for (rel, path) in files {
        let report = match std::fs::read(&path) {
            Ok(data) => audit_package_bytes(&rel, &data, options),
            Err(err) => {
                let mut r = Report::new(rel);
                r.error("file.read", format!("cannot read file: {err}"), "");
                r
            }
        };
        reports.push(report);
    }
    reports
}

// ---------------------------------------------------------------------------
// Synthetic fixtures for tests and `--selftest`
// ---------------------------------------------------------------------------

pub mod fixtures {
    //! Minimal but structurally valid packages for exercising the audit:
    //! a real compound file with the Formularly streams, EMF and placeable
    //! WMF pictures with Formularly comment records, and complete DOCX/PPTX
    //! packages carrying inline, display and numbered own equations.

    use super::*;
    use std::io::Write;
    use zip::write::SimpleFileOptions;

    pub const EQ1: &str = "eq_TEST00000001";
    pub const EQ2: &str = "eq_TEST00000002";
    pub const EQ3: &str = "eq_TEST00000003";

    fn put(entries: &mut BTreeMap<String, Vec<u8>>, name: &str, data: impl Into<Vec<u8>>) {
        entries.insert(name.to_string(), data.into());
    }

    /// Deterministic zip archive from a map of parts.
    pub fn zip_package(entries: &BTreeMap<String, Vec<u8>>) -> Vec<u8> {
        let mut buf = std::io::Cursor::new(Vec::new());
        {
            let mut writer = zip::ZipWriter::new(&mut buf);
            let opts = SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
            for (name, data) in entries {
                writer.start_file(name.clone(), opts).expect("zip entry");
                writer.write_all(data).expect("zip write");
            }
            writer.finish().expect("zip finish");
        }
        buf.into_inner()
    }

    fn le16(v: u16) -> [u8; 2] {
        v.to_le_bytes()
    }
    fn le32(v: u32) -> [u8; 4] {
        v.to_le_bytes()
    }

    fn cfb_name_key(name: &str) -> (usize, Vec<u16>) {
        let units: Vec<u16> = name.encode_utf16().collect();
        let upper: Vec<u16> = units
            .iter()
            .map(|&u| {
                let ch = char::from_u32(u as u32).unwrap_or('\u{FFFD}');
                let up = ch.to_uppercase().collect::<String>();
                let mut it = up.chars();
                match (it.next(), it.next()) {
                    (Some(c), None) if (c as u32) < 0x10000 => c as u16,
                    _ => u,
                }
            })
            .collect();
        (units.len(), upper)
    }

    fn build_bst(sorted: &[usize], left: &mut [u32], right: &mut [u32]) -> usize {
        let mid = sorted.len() / 2;
        let idx = sorted[mid];
        if mid > 0 {
            left[idx] = build_bst(&sorted[..mid], left, right) as u32;
        }
        if mid + 1 < sorted.len() {
            right[idx] = build_bst(&sorted[mid + 1..], left, right) as u32;
        }
        idx
    }

    /// Write a version 3 compound file from named streams.
    pub fn cfb(streams: &[(&str, &[u8])], clsid: [u8; 16]) -> Vec<u8> {
        let sector = 512usize;
        let mini_size = 64usize;
        let cutoff = 4096usize;
        let mut mini_stream: Vec<u8> = Vec::new();
        let mut mini_fat: Vec<u32> = Vec::new();
        struct Entry {
            name: String,
            obj_type: u8,
            start: u32,
            size: usize,
            clsid: [u8; 16],
        }
        let mut entries: Vec<Entry> = vec![Entry {
            name: "Root Entry".to_string(),
            obj_type: 5,
            start: ENDOFCHAIN,
            size: 0,
            clsid,
        }];
        for (name, data) in streams {
            if data.len() >= cutoff {
                // Regular (non-mini) streams are not needed by the fixtures.
                panic!("fixture stream {name} is too large for the mini-stream writer");
            }
            let (start, size) = if data.is_empty() {
                (ENDOFCHAIN, 0usize)
            } else {
                let start = (mini_stream.len() / mini_size) as u32;
                let count = (data.len() + mini_size - 1) / mini_size;
                for i in 0..count {
                    let next = if i + 1 < count { start + i as u32 + 1 } else { ENDOFCHAIN };
                    mini_fat.push(next);
                }
                mini_stream.extend_from_slice(data);
                mini_stream.resize(mini_stream.len() + (count * mini_size - data.len()), 0);
                (start, data.len())
            };
            entries.push(Entry { name: name.to_string(), obj_type: 2, start, size, clsid: [0; 16] });
        }
        let dir_bytes_len = entries.len() * 128;
        let dir_sectors = (dir_bytes_len + sector - 1) / sector;
        let mini_stream_len = mini_stream.len();
        let mini_sectors = (mini_stream_len + sector - 1) / sector;
        let minifat_bytes = mini_fat.len() * 4;
        let minifat_sectors = (minifat_bytes + sector - 1) / sector;
        let mut total_sectors = dir_sectors + mini_sectors + minifat_sectors;
        let fat_sectors = loop {
            let n = (total_sectors + 1 + sector / 4 - 1) / (sector / 4);
            let n = n.max(1);
            if total_sectors + n == total_sectors + n {
                let candidate = total_sectors + n;
                if (candidate as f64) <= (n * (sector / 4)) as f64 {
                    break n;
                }
            }
            total_sectors += 1;
        };
        total_sectors += fat_sectors;
        let mut fat: Vec<u32> = vec![FREESECT; fat_sectors * (sector / 4)];
        let mut next_sector = 0usize;
        let dir_start = next_sector as u32;
        for i in 0..dir_sectors {
            let sid = next_sector + i;
            fat[sid] = if i + 1 < dir_sectors { (sid + 1) as u32 } else { ENDOFCHAIN };
        }
        next_sector += dir_sectors;
        let mini_start = next_sector as u32;
        for i in 0..mini_sectors {
            let sid = next_sector + i;
            fat[sid] = if i + 1 < mini_sectors { (sid + 1) as u32 } else { ENDOFCHAIN };
        }
        next_sector += mini_sectors;
        let minifat_start = next_sector as u32;
        for i in 0..minifat_sectors {
            let sid = next_sector + i;
            fat[sid] = if i + 1 < minifat_sectors { (sid + 1) as u32 } else { ENDOFCHAIN };
        }
        next_sector += minifat_sectors;
        let fat_start = next_sector;
        for i in 0..fat_sectors {
            fat[fat_start + i] = 0xFFFF_FFFD;
        }
        debug_assert_eq!(fat_start + fat_sectors, total_sectors);
        entries[0].start = if mini_stream_len > 0 { mini_start } else { ENDOFCHAIN };
        entries[0].size = mini_stream_len;

        // Directory entries: index 0 is the root; stream entries form a BST.
        let mut left = vec![0xFFFF_FFFFu32; entries.len()];
        let mut right = vec![0xFFFF_FFFFu32; entries.len()];
        let mut sorted: Vec<usize> = (1..entries.len()).collect();
        sorted.sort_by_key(|&i| cfb_name_key(&entries[i].name));
        let child = if sorted.is_empty() { 0xFFFF_FFFFu32 } else { build_bst(&sorted, &mut left, &mut right) as u32 };

        let mut dir_bytes = vec![0u8; dir_sectors * sector];
        for (i, entry) in entries.iter().enumerate() {
            let base = i * 128;
            let units: Vec<u16> = entry.name.encode_utf16().collect();
            for (j, u) in units.iter().enumerate() {
                let bytes = u.to_le_bytes();
                dir_bytes[base + j * 2] = bytes[0];
                dir_bytes[base + j * 2 + 1] = bytes[1];
            }
            let name_len = ((units.len() + 1) * 2) as u16;
            dir_bytes[base + 64..base + 66].copy_from_slice(&le16(name_len));
            dir_bytes[base + 66] = entry.obj_type;
            dir_bytes[base + 67] = 1; // black
            let l = if i == 0 { 0xFFFF_FFFF } else { left[i] };
            let r = if i == 0 { 0xFFFF_FFFF } else { right[i] };
            let c = if i == 0 { child } else { 0xFFFF_FFFF };
            dir_bytes[base + 68..base + 72].copy_from_slice(&le32(l));
            dir_bytes[base + 72..base + 76].copy_from_slice(&le32(r));
            dir_bytes[base + 76..base + 80].copy_from_slice(&le32(c));
            dir_bytes[base + 80..base + 96].copy_from_slice(&entry.clsid);
            dir_bytes[base + 116..base + 120].copy_from_slice(&le32(entry.start));
            dir_bytes[base + 120..base + 128].copy_from_slice(&(entry.size as u64).to_le_bytes());
        }
        let mut minifat_padded = vec![0u8; minifat_sectors * sector];
        for (i, v) in mini_fat.iter().enumerate() {
            minifat_padded[i * 4..i * 4 + 4].copy_from_slice(&le32(*v));
        }
        let mut mini_padded = mini_stream.clone();
        mini_padded.resize(mini_sectors * sector, 0);
        let mut fat_bytes = vec![0u8; fat_sectors * sector];
        for (i, v) in fat.iter().enumerate() {
            fat_bytes[i * 4..i * 4 + 4].copy_from_slice(&le32(*v));
        }
        let mut out = vec![0u8; 512];
        out[0..8].copy_from_slice(&CFB_SIGNATURE);
        out[24..26].copy_from_slice(&le16(0x003E));
        out[26..28].copy_from_slice(&le16(3));
        out[28..30].copy_from_slice(&le16(0xFFFE));
        out[30..32].copy_from_slice(&le16(9));
        out[32..34].copy_from_slice(&le16(6));
        out[44..48].copy_from_slice(&le32(fat_sectors as u32));
        out[48..52].copy_from_slice(&le32(dir_start));
        out[56..60].copy_from_slice(&le32(cutoff as u32));
        out[60..64].copy_from_slice(&le32(minifat_start));
        out[64..68].copy_from_slice(&le32(minifat_sectors as u32));
        out[68..72].copy_from_slice(&le32(0xFFFF_FFFE));
        out[72..76].copy_from_slice(&le32(0));
        for i in 0..109 {
            let v = if i < fat_sectors { (fat_start + i) as u32 } else { 0xFFFF_FFFF };
            out[76 + i * 4..76 + i * 4 + 4].copy_from_slice(&le32(v));
        }
        out.extend_from_slice(&dir_bytes);
        out.extend_from_slice(&mini_padded);
        out.extend_from_slice(&minifat_padded);
        out.extend_from_slice(&fat_bytes);
        out
    }

    pub fn encode_compobj() -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(&le16(1));
        out.extend_from_slice(&le16(0xFFFE));
        out.extend_from_slice(&le32(0x0000_0A03));
        out.extend_from_slice(&le32(0xFFFF_FFFF));
        out.extend_from_slice(&EQUATION_CLSID_BYTES);
        for text in [OLE_USER_TYPE, "Formularly Equation Data", PROGID] {
            let mut raw = text.as_bytes().to_vec();
            raw.push(0);
            out.extend_from_slice(&le32(raw.len() as u32));
            out.extend_from_slice(&raw);
        }
        out.extend_from_slice(&le32(0x71B2_39F4));
        out.extend_from_slice(&le32(0));
        out.extend_from_slice(&le32(0));
        out.extend_from_slice(&le32(0));
        out
    }

    /// Canonical equation payload JSON for one fixture equation.
    pub fn payload_json(
        id: &str,
        kind: &str,
        latex: &str,
        width_pt: f64,
        height_pt: f64,
        baseline_pt: f64,
        preview: &[u8],
    ) -> String {
        let value = json!({
            "format": PAYLOAD_FORMAT,
            "format_version": PAYLOAD_VERSION,
            "id": id,
            "rev": 1,
            "kind": kind,
            "source": "editor",
            "ast": {"version": 1, "type": "math", "style": kind, "children": []},
            "latex": latex,
            "semantic_hash": "a".repeat(64),
            "format_hash": "b".repeat(64),
            "created": "2026-01-01T00:00:00Z",
            "updated": "2026-01-01T00:00:00Z",
            "render": {
                "width_pt": width_pt,
                "height_pt": height_pt,
                "baseline_pt": baseline_pt,
                "depth_pt": baseline_pt,
                "preview": "emf",
                "preview_sha256": sha256_hex(preview),
                "preview_bytes": preview.len(),
            },
        });
        serde_json::to_string(&value).expect("payload json")
    }

    /// Compound file with the standard Formularly streams.
    pub fn ole_object(payload_json: &str, preview: &[u8]) -> Vec<u8> {
        let compobj = encode_compobj();
        let ole: Vec<u8> = {
            let mut v = Vec::new();
            v.extend_from_slice(&le32(0x0200_0001));
            v.extend_from_slice(&le32(0x0000_0008));
            v.extend_from_slice(&[0u8; 12]);
            v
        };
        let objinfo = [0u8, 0, 3, 0, 4, 0];
        cfb(
            &[
                (STREAM_COMPOBJ, &compobj),
                (STREAM_OLE, &ole),
                (STREAM_OBJINFO, &objinfo),
                (STREAM_EQUATION, payload_json.as_bytes()),
                (STREAM_PREVIEW, preview),
            ],
            EQUATION_CLSID_BYTES,
        )
    }

    /// Comment payload carried in the EMF/WMF Formularly comment record.
    pub fn picture_comment(payload_json: &str, baseline_pt: f64) -> Vec<u8> {
        let mut data = Vec::new();
        data.extend_from_slice(b"Formularly");
        data.push(0);
        data.extend_from_slice(&le16((baseline_pt * 16.0).round() as u16));
        data.extend_from_slice(payload_json.as_bytes());
        data
    }

    /// Minimal valid EMF picture with a Formularly comment record.
    pub fn emf(width_pt: f64, height_pt: f64, baseline_pt: f64, payload_json: &str) -> Vec<u8> {
        let mut cdata = picture_comment(payload_json, baseline_pt);
        while cdata.len() % 4 != 0 {
            cdata.push(0);
        }
        let comment_size = 12 + cdata.len();
        let mut records: Vec<u8> = Vec::new();
        records.extend_from_slice(&le32(70));
        records.extend_from_slice(&le32(comment_size as u32));
        records.extend_from_slice(&le32(cdata.len() as u32));
        records.extend_from_slice(&cdata);
        // EMR_MOVETOEX (27) and EMR_LINETO (54)
        records.extend_from_slice(&le32(27));
        records.extend_from_slice(&le32(16));
        records.extend_from_slice(&le32(0));
        records.extend_from_slice(&le32(0));
        records.extend_from_slice(&le32(54));
        records.extend_from_slice(&le32(16));
        records.extend_from_slice(&le32((width_pt * 96.0 / 72.0).round() as u32));
        records.extend_from_slice(&le32((height_pt * 96.0 / 72.0).round() as u32));
        // EMR_EOF (14), 20 bytes
        records.extend_from_slice(&le32(14));
        records.extend_from_slice(&le32(20));
        records.extend_from_slice(&le32(0));
        records.extend_from_slice(&le32(0));
        records.extend_from_slice(&le32(20));
        let total = 88 + records.len();
        let mut out = vec![0u8; 88];
        out[0..4].copy_from_slice(&le32(1));
        out[4..8].copy_from_slice(&le32(88));
        out[8..12].copy_from_slice(&le32(0));
        out[12..16].copy_from_slice(&le32(0));
        out[16..20].copy_from_slice(&le32((width_pt * 96.0 / 72.0).round() as u32));
        out[20..24].copy_from_slice(&le32((height_pt * 96.0 / 72.0).round() as u32));
        out[24..28].copy_from_slice(&le32(0));
        out[28..32].copy_from_slice(&le32(0));
        out[32..36].copy_from_slice(&le32((width_pt * 2540.0 / 72.0).round() as u32));
        out[36..40].copy_from_slice(&le32((height_pt * 2540.0 / 72.0).round() as u32));
        out[40..44].copy_from_slice(b" EMF");
        out[44..48].copy_from_slice(&le32(0x0001_0000));
        out[48..52].copy_from_slice(&le32(total as u32));
        out[52..56].copy_from_slice(&le32(4));
        out[56..58].copy_from_slice(&le16(1));
        out.extend_from_slice(&records);
        out
    }

    /// Minimal placeable WMF picture with a Formularly comment record.
    pub fn wmf(width_pt: f64, height_pt: f64, baseline_pt: f64, payload_json: &str) -> Vec<u8> {
        let mut cdata = picture_comment(payload_json, baseline_pt);
        if cdata.len() % 2 == 1 {
            cdata.push(0);
        }
        let mut recs: Vec<u8> = Vec::new();
        let esc_words = 5 + cdata.len() / 2;
        recs.extend_from_slice(&le32(esc_words as u32));
        recs.extend_from_slice(&le16(0x0626));
        recs.extend_from_slice(&le16(15));
        recs.extend_from_slice(&le16(cdata.len() as u16));
        recs.extend_from_slice(&cdata);
        // META_MOVETO (0x0214): y, x (5 words including size and function)
        recs.extend_from_slice(&le32(5));
        recs.extend_from_slice(&le16(0x0214));
        recs.extend_from_slice(&le16(0));
        recs.extend_from_slice(&le16(0));
        // META_LINETO (0x0213): y, x (5 words)
        recs.extend_from_slice(&le32(5));
        recs.extend_from_slice(&le16(0x0213));
        recs.extend_from_slice(&le16((height_pt * 32.0).round() as u16));
        recs.extend_from_slice(&le16((width_pt * 32.0).round() as u16));
        // META_EOF (0)
        recs.extend_from_slice(&le32(3));
        recs.extend_from_slice(&le16(0));
        let std_words = 9 + recs.len() / 2;
        let mut placeable = vec![0u8; 22];
        placeable[0..4].copy_from_slice(&[0xD7, 0xCD, 0xC6, 0x9A]);
        placeable[6..8].copy_from_slice(&le16(0));
        placeable[8..10].copy_from_slice(&le16(0));
        placeable[10..12].copy_from_slice(&le16((width_pt * 32.0).round() as u16));
        placeable[12..14].copy_from_slice(&le16((height_pt * 32.0).round() as u16));
        placeable[14..16].copy_from_slice(&le16(2305));
        placeable[16..20].copy_from_slice(&le32(0));
        let mut checksum: u16 = 0;
        for i in 0..10 {
            checksum ^= u16::from_le_bytes([placeable[i * 2], placeable[i * 2 + 1]]);
        }
        placeable[20..22].copy_from_slice(&le16(checksum));
        let mut std = vec![0u8; 18];
        std[0..2].copy_from_slice(&le16(1));
        std[2..4].copy_from_slice(&le16(9));
        std[4..6].copy_from_slice(&le16(0x0300));
        std[6..10].copy_from_slice(&le32(std_words as u32));
        std[10..12].copy_from_slice(&le16(0));
        std[12..14].copy_from_slice(&le16(esc_words.max(4) as u16));
        std[14..16].copy_from_slice(&le16(0));
        let mut out = placeable;
        out.extend_from_slice(&std);
        out.extend_from_slice(&recs);
        out
    }

    fn vml_shapetype() -> &'static str {
        "<v:shapetype id=\"_x0000_t75\" coordsize=\"21600,21600\" o:spt=\"75\" o:preferrelative=\"t\" path=\"m@4@5l@4@11@9@11@9@5xe\" filled=\"f\" stroked=\"f\"><v:stroke joinstyle=\"miter\"/><v:formulas/><v:path o:extrusionok=\"f\" gradientshapeok=\"t\" o:connecttype=\"rect\"/><o:lock v:ext=\"edit\" aspectratio=\"t\"/></v:shapetype>"
    }

    fn vml_object(
        include_shapetype: bool,
        shape_id: &str,
        object_id: &str,
        width_pt: f64,
        height_pt: f64,
        media_rid: &str,
        ole_rid: &str,
        alt: &str,
    ) -> String {
        let w = format!("{width_pt}");
        let h = format!("{height_pt}");
        format!(
            "<w:object w:dxaOrig=\"{dxa}\" w:dyaOrig=\"{dya}\">{shapetype}<v:shape id=\"{shape_id}\" type=\"#_x0000_t75\" style=\"width:{w}pt;height:{h}pt\" o:ole=\"\" alt=\"{alt}\"><v:imagedata r:id=\"{media_rid}\" o:title=\"\"/></v:shape><o:OLEObject Type=\"Embed\" ProgID=\"Formularly.Equation\" ShapeID=\"{shape_id}\" DrawAspect=\"Content\" ObjectID=\"{object_id}\" r:id=\"{ole_rid}\"/></w:object>",
            dxa = (width_pt * 20.0).round() as i64,
            dya = (height_pt * 20.0).round() as i64,
            shapetype = if include_shapetype { vml_shapetype() } else { "" },
        )
    }

    fn store_record_ns(prefix: &str, id: &str, kind: &str, latex: &str, anchor_json: &str, assets_json: &str) -> String {
        format!(
            "<{prefix}:equation id=\"{id}\" kind=\"{kind}\" rev=\"1\" source=\"editor\"><{prefix}:hashes semantic=\"{sem}\" format=\"{fmt}\"/><{prefix}:ast><![CDATA[{{\"version\":1,\"type\":\"math\",\"style\":\"{kind}\",\"children\":[]}}]]></{prefix}:ast><{prefix}:latex><![CDATA[{latex}]]></{prefix}:latex><{prefix}:anchor><![CDATA[{anchor_json}]]></{prefix}:anchor><{prefix}:assets><![CDATA[{assets_json}]]></{prefix}:assets></{prefix}:equation>",
            sem = "a".repeat(64),
            fmt = "b".repeat(64),
        )
    }

    fn store_record(id: &str, kind: &str, latex: &str, anchor_json: &str, assets_json: &str) -> String {
        store_record_ns("eqe", id, kind, latex, anchor_json, assets_json)
    }

    fn store_xml(records: &[String], legacy: bool) -> String {
        if legacy {
            format!(
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?><meq:equations xmlns:meq=\"{NS_MEQ}\" version=\"1\" generator=\"formularly 0.4.1.0\">{}</meq:equations>",
                records.join("")
            )
        } else {
            format!(
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?><eqe:equations xmlns:eqe=\"{NS_FEO}\" version=\"1\" generator=\"formularly 0.4.1.0\">{}</eqe:equations>",
                records.join("")
            )
        }
    }

    fn store_props(item_id: &str, schema_uri: &str) -> String {
        format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><ds:datastoreItem xmlns:ds=\"{NS_DS}\" ds:itemID=\"{item_id}\"><ds:schemaRefs><ds:schemaRef ds:uri=\"{schema_uri}\"/></ds:schemaRefs></ds:datastoreItem>"
        )
    }

    fn store_rels() -> &'static str {
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps\" Target=\"itemProps1.xml\"/></Relationships>"
    }

    fn settings_xml(compat: &str) -> String {
        format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><w:settings xmlns:w=\"{NS_W}\"><w:compat><w:compatSetting w:name=\"compatibilityMode\" w:uri=\"http://schemas.microsoft.com/office/word\" w:val=\"{compat}\"/></w:compat></w:settings>"
        )
    }

    /// Entries of a complete own-equation DOCX with three equations: one
    /// inline, one centred display equation and one numbered display equation.
    pub fn own_docx_entries() -> BTreeMap<String, Vec<u8>> {
        let mut entries: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        let eqs = [
            (EQ1, "inline", "x^2", 40.0, 20.0, 4.0, "_x0000_i1025", "_100000001"),
            (EQ2, "display", "\\frac{1}{2}", 100.0, 30.0, 6.0, "_x0000_i1026", "_100000002"),
            (EQ3, "display", "E = mc^2", 80.0, 24.0, 5.0, "_x0000_i1027", "_100000003"),
        ];
        let mut records = Vec::new();
        for (id, kind, latex, w, h, baseline, shape_id, _obj_id) in eqs {
            let emf_part = format!("word/media/eqe_{id}.emf");
            let bin_part = format!("word/embeddings/eqe_{id}.bin");
            let terse = format!("{{\"schema\":\"formularly.equation.picture/1\",\"id\":\"{id}\"}}");
            let emf_bytes = emf(w, h, baseline, &terse);
            let payload = payload_json(id, kind, latex, w, h, baseline, &emf_bytes);
            let ole = ole_object(&payload, &emf_bytes);
            put(&mut entries, &emf_part, emf_bytes);
            put(&mut entries, &bin_part, ole);
            let anchor_json = format!("{{\"part\":\"word/document.xml\",\"type\":\"object\",\"shape\":\"{shape_id}\"}}");
            let assets_json = format!("{{\"emf\":\"{emf_part}\",\"ole\":\"{bin_part}\"}}");
            records.push(store_record(id, kind, latex, &anchor_json, &assets_json));
        }
        let obj1 = vml_object(true, "_x0000_i1025", "_100000001", 40.0, 20.0, "rId4", "rId3", "x squared");
        let obj2 = vml_object(false, "_x0000_i1026", "_100000002", 100.0, 30.0, "rId6", "rId5", "one half");
        let obj3 = vml_object(false, "_x0000_i1027", "_100000003", 80.0, 24.0, "rId8", "rId7", "E = mc^2");
        let document = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><w:document xmlns:w=\"{NS_W}\" xmlns:v=\"{NS_V}\" xmlns:o=\"{NS_O}\" xmlns:r=\"{NS_R}\" xmlns:m=\"{NS_M}\" xmlns:mc=\"{NS_MC}\" xmlns:wp=\"{NS_WP}\" xmlns:a=\"{NS_A}\" xmlns:pic=\"{NS_PIC}\"><w:body>\
             <w:p><w:r><w:t xml:space=\"preserve\">Inline </w:t></w:r><w:r><w:rPr><w:position w:val=\"-8\"/></w:rPr>{obj1}</w:r><w:r><w:t xml:space=\"preserve\"> end.</w:t></w:r></w:p>\
             <w:p><w:pPr><w:tabs><w:tab w:val=\"center\" w:pos=\"4320\"/><w:tab w:val=\"right\" w:pos=\"8640\"/></w:tabs></w:pPr><w:r><w:tab/></w:r><w:r>{obj2}</w:r></w:p>\
             <w:p><w:pPr><w:tabs><w:tab w:val=\"center\" w:pos=\"4320\"/><w:tab w:val=\"right\" w:pos=\"8640\"/></w:tabs></w:pPr><w:r><w:tab/></w:r><w:r>{obj3}</w:r><w:r><w:tab/></w:r><w:bookmarkStart w:id=\"0\" w:name=\"meqnum_TEST00000003\"/><w:r><w:t>(</w:t></w:r><w:r><w:fldChar w:fldCharType=\"begin\"/></w:r><w:r><w:instrText xml:space=\"preserve\"> SEQ Equation \\* ARABIC </w:instrText></w:r><w:r><w:fldChar w:fldCharType=\"separate\"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType=\"end\"/></w:r><w:r><w:t>)</w:t></w:r><w:bookmarkEnd w:id=\"0\"/></w:p>\
             <w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/><w:pgMar w:top=\"1440\" w:right=\"1800\" w:bottom=\"1440\" w:left=\"1800\"/></w:sectPr></w:body></w:document>"
        );
        let document_rels = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">\
             <Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings\" Target=\"settings.xml\"/>\
             <Relationship Id=\"rId2\" Type=\"{REL_CUSTOM_XML}\" Target=\"../customXml/item1.xml\"/>\
             <Relationship Id=\"rId3\" Type=\"{REL_OLE_OBJECT}\" Target=\"embeddings/eqe_{EQ1}.bin\"/>\
             <Relationship Id=\"rId4\" Type=\"{REL_IMAGE}\" Target=\"media/eqe_{EQ1}.emf\"/>\
             <Relationship Id=\"rId5\" Type=\"{REL_OLE_OBJECT}\" Target=\"embeddings/eqe_{EQ2}.bin\"/>\
             <Relationship Id=\"rId6\" Type=\"{REL_IMAGE}\" Target=\"media/eqe_{EQ2}.emf\"/>\
             <Relationship Id=\"rId7\" Type=\"{REL_OLE_OBJECT}\" Target=\"embeddings/eqe_{EQ3}.bin\"/>\
             <Relationship Id=\"rId8\" Type=\"{REL_IMAGE}\" Target=\"media/eqe_{EQ3}.emf\"/></Relationships>"
        );
        let content_types = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Types xmlns=\"{NS_CT}\"><Default Extension=\"rels\" ContentType=\"{CT_RELS}\"/><Default Extension=\"xml\" ContentType=\"application/xml\"/><Default Extension=\"emf\" ContentType=\"image/x-emf\"/><Default Extension=\"bin\" ContentType=\"{CT_OLE}\"/><Override PartName=\"/word/document.xml\" ContentType=\"{CT_DOCX_MAIN}\"/><Override PartName=\"/word/settings.xml\" ContentType=\"{CT_SETTINGS}\"/><Override PartName=\"/customXml/itemProps1.xml\" ContentType=\"{CT_CUSTOM_XML_PROPS}\"/></Types>"
        );
        let root_rels = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"word/document.xml\"/></Relationships>".to_string();
        put(&mut entries, "[Content_Types].xml", content_types);
        put(&mut entries, "_rels/.rels", root_rels);
        put(&mut entries, "word/document.xml", document);
        put(&mut entries, "word/_rels/document.xml.rels", document_rels);
        put(&mut entries, "word/settings.xml", settings_xml("15"));
        put(&mut entries, "customXml/item1.xml", store_xml(&records, false));
        put(&mut entries, "customXml/itemProps1.xml", store_props("{11111111-2222-3333-4444-555555555555}", NS_FEO));
        put(&mut entries, "customXml/_rels/item1.xml.rels", store_rels());
        entries
    }

    pub fn own_docx_bytes() -> Vec<u8> {
        zip_package(&own_docx_entries())
    }

    /// Write the synthetic packages into `dir` and return their file names.
    pub fn write_all(dir: &std::path::Path) -> std::io::Result<Vec<String>> {
        std::fs::create_dir_all(dir)?;
        let files: [(&str, Vec<u8>); 4] = [
            ("own.docx", own_docx_bytes()),
            ("own-wmf.docx", own_docx_wmf_bytes()),
            ("own.pptx", own_pptx_bytes()),
            ("legacy.docx", legacy_docx_bytes()),
        ];
        let mut names = Vec::new();
        for (name, bytes) in files {
            std::fs::write(dir.join(name), bytes)?;
            names.push(name.to_string());
        }
        Ok(names)
    }

    /// Same document as [`own_docx_entries`] but with placeable WMF pictures.
    pub fn own_docx_wmf_entries() -> BTreeMap<String, Vec<u8>> {
        let mut entries = own_docx_entries();
        let eqs = [
            (EQ1, "inline", "x^2", 40.0, 20.0, 4.0),
            (EQ2, "display", "\\frac{1}{2}", 100.0, 30.0, 6.0),
            (EQ3, "display", "E = mc^2", 80.0, 24.0, 5.0),
        ];
        for (id, kind, latex, w, h, baseline) in eqs {
            let terse = format!("{{\"schema\":\"formularly.equation.picture/1\",\"id\":\"{id}\"}}");
            let wmf_bytes = wmf(w, h, baseline, &terse);
            let payload = payload_json(id, kind, latex, w, h, baseline, &wmf_bytes);
            let ole = ole_object(&payload, &wmf_bytes);
            entries.insert(format!("word/media/eqe_{id}.wmf"), wmf_bytes);
            entries.insert(format!("word/embeddings/eqe_{id}.bin"), ole);
            entries.remove(&format!("word/media/eqe_{id}.emf"));
        }
        let ct = String::from_utf8(entries["[Content_Types].xml"].clone())
            .unwrap()
            .replace("emf", "wmf")
            .replace("image/x-wmf", "image/x-wmf");
        entries.insert("[Content_Types].xml".into(), ct.into_bytes());
        let doc = String::from_utf8(entries["word/document.xml"].clone())
            .unwrap()
            .replace(".emf", ".wmf");
        entries.insert("word/document.xml".into(), doc.into_bytes());
        let rels = String::from_utf8(entries["word/_rels/document.xml.rels"].clone())
            .unwrap()
            .replace(".emf", ".wmf");
        entries.insert("word/_rels/document.xml.rels".into(), rels.into_bytes());
        let store = String::from_utf8(entries["customXml/item1.xml"].clone())
            .unwrap()
            .replace(".emf", ".wmf");
        entries.insert("customXml/item1.xml".into(), store.into_bytes());
        entries
    }

    pub fn own_docx_wmf_bytes() -> Vec<u8> {
        zip_package(&own_docx_wmf_entries())
    }

    fn pptx_frame(
        shape_id: i64,
        eq_id: &str,
        descr: &str,
        x: i64,
        y: i64,
        cx: i64,
        cy: i64,
        ole_rid: &str,
        img_rid: &str,
    ) -> String {
        format!(
            "<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id=\"{shape_id}\" name=\"Formularly Equation {eq_id}\" descr=\"{descr}\"/><p:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect=\"1\"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x=\"{x}\" y=\"{y}\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></p:xfrm><a:graphic><a:graphicData uri=\"{OBJ_INFO_URI}\"><mc:AlternateContent><mc:Choice Requires=\"v\"><p:oleObj name=\"Equation\" r:id=\"{ole_rid}\" imgW=\"{cx}\" imgH=\"{cy}\" progId=\"Formularly.Equation\"><p:embed/></p:oleObj></mc:Choice><mc:Fallback><p:oleObj name=\"Equation\" r:id=\"{ole_rid}\" imgW=\"{cx}\" imgH=\"{cy}\" progId=\"Formularly.Equation\"><p:embed/><p:pic><p:nvPicPr><p:cNvPr id=\"0\" name=\"\"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed=\"{img_rid}\"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x=\"{x}\" y=\"{y}\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr></p:pic></p:oleObj></mc:Fallback></mc:AlternateContent></a:graphicData></a:graphic></p:graphicFrame>"
        )
    }

    /// Entries of a complete own-equation PPTX with two centred equations,
    /// the second carrying an `(1)` number text box.
    pub fn own_pptx_entries() -> BTreeMap<String, Vec<u8>> {
        let mut entries: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        let eqs = [
            (EQ1, "x^2", 100.0, 30.0, 6.0, 3937000i64, 1000000i64, 1270000i64, 381000i64, "rId2", "rId3", "x squared"),
            (EQ2, "E = mc^2", 80.0, 24.0, 5.0, 4064000, 2500000, 1016000, 304800, "rId4", "rId5", "E = mc^2"),
        ];
        let mut records = Vec::new();
        for (id, latex, w, h, baseline, _x, _y, cx, cy, _ole_rid, _img_rid, _descr) in eqs {
            let emf_part = format!("ppt/media/eqe_{id}.emf");
            let bin_part = format!("ppt/embeddings/oleObject{}.bin", if id == EQ1 { 1 } else { 2 });
            let terse = format!("{{\"schema\":\"formularly.equation.picture/1\",\"id\":\"{id}\"}}");
            let emf_bytes = emf(w, h, baseline, &terse);
            let payload = payload_json(id, "display", latex, w, h, baseline, &emf_bytes);
            let ole = ole_object(&payload, &emf_bytes);
            put(&mut entries, &emf_part, emf_bytes);
            put(&mut entries, &bin_part, ole);
            let anchor_json = format!("{{\"part\":\"ppt/slides/slide1.xml\",\"shape_id\":\"{}\"}}", if id == EQ1 { 2 } else { 3 });
            let assets_json = format!("{{\"emf\":\"{emf_part}\",\"ole\":\"{bin_part}\"}}");
            records.push(store_record(id, "display", latex, &anchor_json, &assets_json));
            let _ = (cx, cy);
        }
        let frame1 = pptx_frame(2, EQ1, "x squared", 3937000, 1000000, 1270000, 381000, "rId2", "rId3");
        let frame2 = pptx_frame(3, EQ2, "E = mc^2", 4064000, 2500000, 1016000, 304800, "rId4", "rId5");
        let number_box = "<p:sp><p:nvSpPr><p:cNvPr id=\"4\" name=\"Equation Number\" descr=\"Equation number\"/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x=\"8500000\" y=\"2500000\"/><a:ext cx=\"400000\" cy=\"400000\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang=\"en-US\"/><a:t>(1)</a:t></a:r></a:p></p:txBody></p:sp>";
        let slide = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><p:sld xmlns:p=\"{NS_P}\" xmlns:a=\"{NS_A}\" xmlns:r=\"{NS_R}\" xmlns:m=\"{NS_M}\" xmlns:a14=\"{NS_A14}\" xmlns:mc=\"{NS_MC}\" xmlns:v=\"{NS_V}\" xmlns:w=\"{NS_W}\"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id=\"1\" name=\"\"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{frame1}{frame2}{number_box}</p:spTree></p:cSld></p:sld>"
        );
        let presentation = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><p:presentation xmlns:p=\"{NS_P}\" xmlns:r=\"{NS_R}\" xmlns:a=\"{NS_A}\"><p:sldIdLst><p:sldId id=\"256\" r:id=\"rId2\"/></p:sldIdLst><p:sldSz cx=\"9144000\" cy=\"6858000\"/><p:custDataLst><p:custData r:id=\"rId1\"/></p:custDataLst></p:presentation>"
        );
        let presentation_rels = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"{REL_CUSTOM_XML}\" Target=\"../customXml/item1.xml\"/><Relationship Id=\"rId2\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide\" Target=\"slides/slide1.xml\"/></Relationships>"
        );
        let slide_rels = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId2\" Type=\"{REL_OLE_OBJECT}\" Target=\"../embeddings/oleObject1.bin\"/><Relationship Id=\"rId3\" Type=\"{REL_IMAGE}\" Target=\"../media/eqe_{EQ1}.emf\"/><Relationship Id=\"rId4\" Type=\"{REL_OLE_OBJECT}\" Target=\"../embeddings/oleObject2.bin\"/><Relationship Id=\"rId5\" Type=\"{REL_IMAGE}\" Target=\"../media/eqe_{EQ2}.emf\"/></Relationships>"
        );
        let content_types = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Types xmlns=\"{NS_CT}\"><Default Extension=\"rels\" ContentType=\"{CT_RELS}\"/><Default Extension=\"xml\" ContentType=\"application/xml\"/><Default Extension=\"emf\" ContentType=\"image/x-emf\"/><Default Extension=\"bin\" ContentType=\"{CT_OLE}\"/><Override PartName=\"/ppt/presentation.xml\" ContentType=\"{CT_PPTX_MAIN}\"/><Override PartName=\"/ppt/slides/slide1.xml\" ContentType=\"{CT_SLIDE}\"/><Override PartName=\"/customXml/itemProps1.xml\" ContentType=\"{CT_CUSTOM_XML_PROPS}\"/></Types>"
        );
        let root_rels = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"ppt/presentation.xml\"/></Relationships>".to_string();
        put(&mut entries, "[Content_Types].xml", content_types);
        put(&mut entries, "_rels/.rels", root_rels);
        put(&mut entries, "ppt/presentation.xml", presentation);
        put(&mut entries, "ppt/_rels/presentation.xml.rels", presentation_rels);
        put(&mut entries, "ppt/slides/slide1.xml", slide);
        put(&mut entries, "ppt/slides/_rels/slide1.xml.rels", slide_rels);
        put(&mut entries, "customXml/item1.xml", store_xml(&records, false));
        put(&mut entries, "customXml/itemProps1.xml", store_props("{22222222-3333-4444-5555-666666666666}", NS_FEO));
        put(&mut entries, "customXml/_rels/item1.xml.rels", store_rels());
        entries
    }

    pub fn own_pptx_bytes() -> Vec<u8> {
        zip_package(&own_pptx_entries())
    }

    /// Entries of a legacy DOCX whose equation is OMML inside a content
    /// control tagged `meq:<id>`.
    pub fn legacy_docx_entries() -> BTreeMap<String, Vec<u8>> {
        let mut entries: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        let document = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><w:document xmlns:w=\"{NS_W}\" xmlns:m=\"{NS_M}\" xmlns:r=\"{NS_R}\" xmlns:mc=\"{NS_MC}\"><w:body><w:p><w:sdt><w:sdtPr><w:tag w:val=\"meq:{EQ1}\"/><w:id w:val=\"1\"/></w:sdtPr><w:sdtContent><w:p><w:pPr><w:tabs><w:tab w:val=\"center\" w:pos=\"4320\"/><w:tab w:val=\"right\" w:pos=\"8640\"/></w:tabs></w:pPr><w:r><w:tab/></w:r><m:oMathPara><m:oMathParaPr><m:jc m:val=\"center\"/></m:oMathParaPr><m:oMath><m:f><m:num><m:r><m:t>1</m:t></m:r></m:num><m:den><m:r><m:t>2</m:t></m:r></m:den></m:f></m:oMath></m:oMathPara><w:r><w:tab/></w:r><w:bookmarkStart w:id=\"1\" w:name=\"meqnum_TEST00000001\"/><w:r><w:t>(</w:t></w:r><w:r><w:fldChar w:fldCharType=\"begin\"/></w:r><w:r><w:instrText xml:space=\"preserve\"> SEQ Equation \\* ARABIC </w:instrText></w:r><w:r><w:fldChar w:fldCharType=\"separate\"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType=\"end\"/></w:r><w:r><w:t>)</w:t></w:r><w:bookmarkEnd w:id=\"1\"/></w:p></w:sdtContent></w:sdt></w:p><w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/><w:pgMar w:top=\"1440\" w:right=\"1800\" w:bottom=\"1440\" w:left=\"1800\"/></w:sectPr></w:body></w:document>"
        );
        let anchor_json = format!("{{\"part\":\"word/document.xml\",\"type\":\"sdt\",\"tag\":\"meq:{EQ1}\"}}");
        let records = vec![store_record_ns("meq", EQ1, "display", "\\frac{1}{2}", &anchor_json, "{}")];
        let content_types = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Types xmlns=\"{NS_CT}\"><Default Extension=\"rels\" ContentType=\"{CT_RELS}\"/><Default Extension=\"xml\" ContentType=\"application/xml\"/><Override PartName=\"/word/document.xml\" ContentType=\"{CT_DOCX_MAIN}\"/><Override PartName=\"/word/settings.xml\" ContentType=\"{CT_SETTINGS}\"/><Override PartName=\"/customXml/item1.xml\" ContentType=\"application/xml\"/><Override PartName=\"/customXml/itemProps1.xml\" ContentType=\"{CT_CUSTOM_XML_PROPS}\"/></Types>"
        );
        let root_rels = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"word/document.xml\"/></Relationships>".to_string();
        let document_rels = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings\" Target=\"settings.xml\"/><Relationship Id=\"rId2\" Type=\"{REL_CUSTOM_XML}\" Target=\"../customXml/item1.xml\"/></Relationships>"
        );
        put(&mut entries, "[Content_Types].xml", content_types);
        put(&mut entries, "_rels/.rels", root_rels);
        put(&mut entries, "word/document.xml", document);
        put(&mut entries, "word/_rels/document.xml.rels", document_rels);
        put(&mut entries, "word/settings.xml", settings_xml("15"));
        put(&mut entries, "customXml/item1.xml", store_xml(&records, true));
        put(&mut entries, "customXml/itemProps1.xml", store_props("{33333333-4444-5555-6666-777777777777}", NS_MEQ));
        put(&mut entries, "customXml/_rels/item1.xml.rels", store_rels());
        entries
    }

    pub fn legacy_docx_bytes() -> Vec<u8> {
        zip_package(&legacy_docx_entries())
    }

    /// A tiny valid PNG (2x1) for raster media checks.
    pub fn png_bytes(w: u32, h: u32) -> Vec<u8> {
        fn chunk(tag: &[u8], payload: &[u8]) -> Vec<u8> {
            let mut out = Vec::new();
            out.extend_from_slice(&(payload.len() as u32).to_be_bytes());
            out.extend_from_slice(tag);
            out.extend_from_slice(payload);
            let mut crc_in = Vec::new();
            crc_in.extend_from_slice(tag);
            crc_in.extend_from_slice(payload);
            out.extend_from_slice(&crc32(&crc_in).to_be_bytes());
            out
        }
        let mut raw = Vec::new();
        for _ in 0..h {
            raw.push(0u8);
            for _ in 0..w {
                raw.extend_from_slice(&[0xFF, 0x00, 0x00, 0xFF]);
            }
        }
        let mut out = b"\x89PNG\r\n\x1a\n".to_vec();
        let mut ihdr = Vec::new();
        ihdr.extend_from_slice(&w.to_be_bytes());
        ihdr.extend_from_slice(&h.to_be_bytes());
        ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);
        out.extend(chunk(b"IHDR", &ihdr));
        // Store the scanlines uncompressed in a zlib container (stored blocks).
        let mut zlib = vec![0x78, 0x01];
        let mut offset = 0usize;
        while offset < raw.len() {
            let take = (raw.len() - offset).min(65535);
            let last = offset + take == raw.len();
            zlib.push(if last { 1 } else { 0 });
            zlib.extend_from_slice(&(take as u16).to_le_bytes());
            zlib.extend_from_slice(&(!(take as u16)).to_le_bytes());
            zlib.extend_from_slice(&raw[offset..offset + take]);
            offset += take;
        }
        let mut a: u32 = 1;
        let mut b: u32 = 0;
        for &byte in &raw {
            a = (a + byte as u32) % 65521;
            b = (b + a) % 65521;
        }
        zlib.extend_from_slice(&((b << 16) | a).to_be_bytes());
        out.extend(chunk(b"IDAT", &zlib));
        out.extend(chunk(b"IEND", &[]));
        out
    }

    /// Run the built-in synthetic checks; returns failure descriptions.
    pub fn selftest() -> Vec<String> {
        let mut failures: Vec<String> = Vec::new();
        fn expect(
            failures: &mut Vec<String>,
            name: &str,
            rep: &Report,
            want_ok: Option<bool>,
            must: &[&str],
            must_not: &[&str],
        ) {
            let codes = rep.codes();
            if let Some(ok) = want_ok {
                if ok && !rep.ok() {
                    failures.push(format!(
                        "{name}: expected ok, got errors {:?}",
                        rep.errors().iter().map(|f| f.code.clone()).collect::<Vec<_>>()
                    ));
                }
                if !ok && rep.ok() {
                    failures.push(format!("{name}: expected errors, got none (warnings {codes:?})"));
                }
            }
            for code in must {
                if !codes.contains(code) {
                    failures.push(format!("{name}: missing finding {code} (got {codes:?})"));
                }
            }
            for code in must_not {
                if codes.contains(code) {
                    failures.push(format!("{name}: unexpected finding {code}"));
                }
            }
        }
        let own = AuditOptions::own();
        let auto = AuditOptions::default();

        let good_docx = own_docx_bytes();
        let rep = audit_package_bytes("own.docx", &good_docx, &own);
        expect(&mut failures, "own-docx-good", &rep, Some(true), &[], &["own.content-control", "own.omml-present", "own.picture-only"]);
        if rep.stats.get("equation_anchors").and_then(|v| v.as_i64()) != Some(3) {
            failures.push(format!("own-docx-good: expected 3 anchors, got {:?}", rep.stats.get("equation_anchors")));
        }
        let rep_auto = audit_package_bytes("own.docx", &good_docx, &auto);
        if rep_auto.profile != "own" {
            failures.push(format!("own-docx-auto: profile {}, expected own", rep_auto.profile));
        }

        let good_pptx = own_pptx_bytes();
        let rep = audit_package_bytes("own.pptx", &good_pptx, &own);
        expect(&mut failures, "own-pptx-good", &rep, Some(true), &[], &["own.picture-only", "own.omml-present"]);
        if rep.stats.get("equation_anchors").and_then(|v| v.as_i64()) != Some(2) {
            failures.push(format!("own-pptx-good: expected 2 anchors, got {:?}", rep.stats.get("equation_anchors")));
        }

        let rep = audit_package_bytes("own-wmf.docx", &own_docx_wmf_bytes(), &own);
        expect(&mut failures, "own-docx-wmf-good", &rep, Some(true), &[], &[]);
        if rep.stats.get("media_wmf").and_then(|v| v.as_i64()) != Some(3) {
            failures.push(format!("own-docx-wmf-good: expected 3 WMF pictures, got {:?}", rep.stats.get("media_wmf")));
        }

        let legacy = legacy_docx_bytes();
        let rep = audit_package_bytes("legacy.docx", &legacy, &auto);
        if rep.profile != "legacy" {
            failures.push(format!("legacy-docx: profile {}, expected legacy", rep.profile));
        }
        expect(&mut failures, "legacy-docx-good", &rep, Some(true), &[], &["own.omml-present"]);

        // Broken DOCX variants
        let mut entries = own_docx_entries();
        entries.remove("[Content_Types].xml");
        expect(&mut failures, "missing-ct", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["ct.missing"], &[]);

        let mut entries = own_docx_entries();
        let settings = String::from_utf8(entries["word/settings.xml"].clone()).unwrap().replace("w:val=\"15\"", "w:val=\"14\"");
        entries.insert("word/settings.xml".into(), settings.into_bytes());
        expect(&mut failures, "compat-14", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["docx.compat-mode"], &[]);

        let mut entries = own_docx_entries();
        let doc = String::from_utf8(entries["word/document.xml"].clone()).unwrap().replace(
            "</w:body>",
            "<w:p><m:oMath><m:r><m:t>y</m:t></m:r></m:oMath></w:p></w:body>",
        );
        entries.insert("word/document.xml".into(), doc.into_bytes());
        expect(&mut failures, "own-omml", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["own.omml-present"], &[]);

        let mut entries = own_docx_entries();
        let doc = String::from_utf8(entries["word/document.xml"].clone()).unwrap();
        let needle = "<w:r><w:object w:dxaOrig=\"2000\"";
        let doc = doc.replacen(needle, "<w:sdt><w:sdtPr/><w:sdtContent><w:r><w:object w:dxaOrig=\"2000\"", 1);
        let doc = doc.replacen("</w:object></w:r></w:p>", "</w:object></w:r></w:sdtContent></w:sdt></w:p>", 1);
        entries.insert("word/document.xml".into(), doc.into_bytes());
        expect(&mut failures, "own-content-control", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["own.content-control"], &[]);

        let mut entries = own_docx_entries();
        let doc = String::from_utf8(entries["word/document.xml"].clone()).unwrap().replace(
            "<w:position w:val=\"-8\"/>",
            "<w:position w:val=\"-4\"/>",
        );
        entries.insert("word/document.xml".into(), doc.into_bytes());
        expect(&mut failures, "baseline-mismatch", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["anchor.baseline-mismatch"], &[]);

        let mut entries = own_docx_entries();
        let doc = String::from_utf8(entries["word/document.xml"].clone()).unwrap().replacen(
            "<w:r><w:tab/></w:r><w:r><w:object w:dxaOrig=\"2000\"",
            "<w:r><w:object w:dxaOrig=\"2000\"",
            1,
        );
        entries.insert("word/document.xml".into(), doc.into_bytes());
        expect(&mut failures, "display-not-centred", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["anchor.display-not-centred"], &[]);

        let mut entries = own_docx_entries();
        let doc = String::from_utf8(entries["word/document.xml"].clone()).unwrap().replace("ProgID=\"Formularly.Equation\"", "ProgID=\"Equation.DSMT4\"");
        entries.insert("word/document.xml".into(), doc.into_bytes());
        expect(&mut failures, "mtef", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["mtef.artifact"], &[]);

        let mut entries = own_docx_entries();
        let doc = String::from_utf8(entries["word/document.xml"].clone()).unwrap()
            .replace("<w:r><w:t>(</w:t></w:r>", "")
            .replace("<w:r><w:t>)</w:t></w:r>", "");
        entries.insert("word/document.xml".into(), doc.into_bytes());
        expect(&mut failures, "number-format", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["docx.number-format"], &[]);

        let mut entries = own_docx_entries();
        entries.insert(format!("word/embeddings/eqe_{EQ1}.bin"), b"not a compound file".to_vec());
        expect(&mut failures, "ole-cfb", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["ole.cfb"], &[]);

        let mut entries = own_docx_entries();
        entries.insert(format!("word/media/eqe_{EQ1}.emf"), png_bytes(4, 2));
        expect(&mut failures, "raster-media", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["own.raster-media"], &[]);

        let mut entries = own_docx_entries();
        let store = String::from_utf8(entries["customXml/item1.xml"].clone()).unwrap().replacen("<![CDATA[{\"version\":1", "<![CDATA[{bad", 1);
        entries.insert("customXml/item1.xml".into(), store.into_bytes());
        expect(&mut failures, "bad-store-json", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["sidecar.ast-json"], &[]);

        let mut entries = own_docx_entries();
        let ct = String::from_utf8(entries["[Content_Types].xml"].clone()).unwrap().replace(
            "<Default Extension=\"emf\" ContentType=\"image/x-emf\"/>",
            "<Default Extension=\"emf\" ContentType=\"image/png\"/>",
        );
        entries.insert("[Content_Types].xml".into(), ct.into_bytes());
        expect(&mut failures, "ct-role", &audit_package_bytes("x.docx", &zip_package(&entries), &own), Some(false), &["ct.role"], &[]);

        // Broken PPTX variants
        let mut entries = own_pptx_entries();
        let slide = String::from_utf8(entries["ppt/slides/slide1.xml"].clone()).unwrap().replace(
            "</p:spTree>",
            "<p:pic><p:nvPicPr><p:cNvPr id=\"9\" name=\"eq\"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed=\"rId3\"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x=\"0\" y=\"0\"/><a:ext cx=\"1270000\" cy=\"381000\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr></p:pic></p:spTree>",
        );
        entries.insert("ppt/slides/slide1.xml".into(), slide.into_bytes());
        expect(&mut failures, "pptx-picture-only", &audit_package_bytes("x.pptx", &zip_package(&entries), &own), Some(false), &["own.picture-only"], &[]);

        let mut entries = own_pptx_entries();
        let slide = String::from_utf8(entries["ppt/slides/slide1.xml"].clone()).unwrap().replace("<a:t>(1)</a:t>", "<a:t>1</a:t>");
        entries.insert("ppt/slides/slide1.xml".into(), slide.into_bytes());
        expect(&mut failures, "pptx-number-format", &audit_package_bytes("x.pptx", &zip_package(&entries), &own), Some(false), &["pptx.number-format"], &[]);

        let mut entries = own_pptx_entries();
        let slide = String::from_utf8(entries["ppt/slides/slide1.xml"].clone()).unwrap().replace(
            "<a:off x=\"3937000\" y=\"1000000\"/>",
            "<a:off x=\"0\" y=\"1000000\"/>",
        );
        entries.insert("ppt/slides/slide1.xml".into(), slide.into_bytes());
        expect(&mut failures, "pptx-off-centre", &audit_package_bytes("x.pptx", &zip_package(&entries), &own), Some(true), &["pptx.centre"], &[]);

        let mut entries = own_pptx_entries();
        entries.insert("ppt/embeddings/oleObject1.bin".into(), b"broken".to_vec());
        expect(&mut failures, "pptx-ole-broken", &audit_package_bytes("x.pptx", &zip_package(&entries), &own), Some(false), &["ole.cfb"], &[]);

        // OMML structure in a legacy document
        let mut entries = legacy_docx_entries();
        let doc = String::from_utf8(entries["word/document.xml"].clone()).unwrap().replace("<m:den><m:r><m:t>2</m:t></m:r></m:den>", "");
        entries.insert("word/document.xml".into(), doc.into_bytes());
        expect(&mut failures, "omml-slot", &audit_package_bytes("x.docx", &zip_package(&entries), &auto), Some(false), &["omml.slot"], &[]);

        failures
    }
}
