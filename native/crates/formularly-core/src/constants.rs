//! Names, identifiers, part names and limits for Formularly equation objects.
//!
//! Everything in this module is the single place where the on-disk
//! vocabulary of the object format is written down.  Writers, readers and
//! validators use these constants so that Word parts, PowerPoint parts and
//! the payload agree.

/// Product version written into documents and pictures.
pub const GENERATOR: &str = "Formularly 0.4.1.0";

// ---------------------------------------------------------------------------
// Payload identity
// ---------------------------------------------------------------------------

pub const PAYLOAD_FORMAT: &str = "formularly-equation";
pub const PAYLOAD_VERSION: i64 = 1;
pub const PAYLOAD_SCHEMA_ID: &str = "urn:formularly:equation:schema:1";

/// Crockford base32 (no I, L, O, U), 60 bits of entropy after the prefix.
pub const ID_ALPHABET: &[u8] = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";

/// Canonical identity tag used in content controls, alt text and picture
/// descriptions.  The prefix is versioned so a future payload format can be
/// told apart without guessing.
pub const TAG_PREFIX: &str = "eqe:v1:";

/// Earlier builds wrote `meq:<id>` or `eqe:<id>`.  Readers accept them and
/// normalise to the canonical id; writers never emit them.
pub const LEGACY_TAG_PREFIXES: &[&str] = &["meq:", "eqe:"];

pub const BOOKMARK_PREFIX: &str = "meq_eq_";
pub const NUMBER_BOOKMARK_PREFIX: &str = "meqnum_";
pub const MAX_BOOKMARK_LENGTH: usize = 40;

/// PowerPoint shape names and tags.
pub const SHAPE_NAME_PREFIX: &str = "Formularly Equation ";
pub const PPT_TAG_ID: &str = "FEQ_ID";
pub const PPT_TAG_REV: &str = "FEQ_REV";
pub const PPT_TAG_HASH: &str = "FEQ_HASH";
pub const PPT_TAG_KIND: &str = "FEQ_KIND";
pub const LEGACY_PPT_TAG_IDS: &[&str] = &["MEQ_EQUATION", "eqe.id"];

/// Windows OLE registration vocabulary.
pub const PROGID: &str = "Formularly.Equation";
pub const PROGID_ALIASES: &[&str] = &["Formularly.Equation", "Formularly.Equation.1"];
pub const REGISTERED_CLSID: &str = "{14209B92-0A1B-571E-AF61-84383679BB38}";
pub const OLE_STREAM_NAME: &str = "Formularly Equation";
pub const OLE_USER_TYPE: &str = "Formularly Equation";
pub const OLE_CLIPBOARD_FORMAT: &str = "Formularly Equation Data";

/// PNG / SVG carrier vocabulary.
pub const PNG_TEXT_KEYWORD: &str = "Formularly";
pub const PNG_ID_KEYWORD: &str = "Formularly-ID";
pub const PNG_SOFTWARE_KEYWORD: &str = "Software";
pub const SVG_METADATA_ID: &str = "formularly-equation";

// ---------------------------------------------------------------------------
// XML namespaces
// ---------------------------------------------------------------------------

pub const FEO_NS: &str = "urn:formularly:equation:1";
pub const LEGACY_MEQ_NS: &str = "urn:openmath:eq:1";

pub const W: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
pub const M: &str = "http://schemas.openxmlformats.org/officeDocument/2006/math";
pub const R: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
pub const WP: &str = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing";
pub const A: &str = "http://schemas.openxmlformats.org/drawingml/2006/main";
pub const PIC: &str = "http://schemas.openxmlformats.org/drawingml/2006/picture";
pub const P: &str = "http://schemas.openxmlformats.org/presentationml/2006/main";
pub const MC: &str = "http://schemas.openxmlformats.org/markup-compatibility/2006";
pub const ASVG: &str = "http://schemas.microsoft.com/office/drawing/2016/SVG/main";
pub const A14: &str = "http://schemas.microsoft.com/office/drawing/2010/main";
pub const V: &str = "urn:schemas-microsoft-com:vml";
pub const O: &str = "urn:schemas-microsoft-com:office:office";
pub const CT: &str = "http://schemas.openxmlformats.org/package/2006/content-types";
pub const PR: &str = "http://schemas.openxmlformats.org/package/2006/relationships";
pub const DS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/customXml";
pub const XML_NS: &str = "http://www.w3.org/XML/1998/namespace";
pub const SVG_NS: &str = "http://www.w3.org/2000/svg";

/// The SVG blip extension identifier PowerPoint and Word use for vector
/// previews alongside a raster fallback.
pub const SVG_BLIP_EXT_URI: &str = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}";

// ---------------------------------------------------------------------------
// OPC content types and relationship types
// ---------------------------------------------------------------------------

pub const CT_XML: &str = "application/xml";
pub const CT_CUSTOM_XML_PROPS: &str =
    "application/vnd.openxmlformats-officedocument.customXmlProperties+xml";
pub const CT_PNG: &str = "image/png";
pub const CT_SVG: &str = "image/svg+xml";
pub const CT_OLE: &str = "application/vnd.openxmlformats-officedocument.oleObject";
pub const CT_TAGS: &str = "application/vnd.openxmlformats-officedocument.presentationml.tags+xml";
pub const CT_RELS: &str = "application/vnd.openxmlformats-package.relationships+xml";
pub const CT_WMF: &str = "image/x-wmf";
pub const CT_EMF: &str = "image/x-emf";

pub const RT_CUSTOM_XML: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml";
pub const RT_CUSTOM_XML_PROPS: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps";
pub const RT_IMAGE: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image";
pub const RT_OLE_OBJECT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject";
pub const RT_TAGS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags";
pub const RT_OFFICE_DOCUMENT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument";

// ---------------------------------------------------------------------------
// Units and limits
// ---------------------------------------------------------------------------

pub const EMU_PER_PT: i64 = 12700;
pub const TWIPS_PER_PT: i64 = 20;
pub const EMU_PER_TWIP: i64 = 635;
pub const HALF_POINTS_PER_PT: i64 = 2;

pub const MAX_PAYLOAD_BYTES: usize = 2 * 1024 * 1024;
pub const MAX_AST_NODES: usize = 100_000;
pub const MAX_AST_DEPTH: usize = 128;
pub const MAX_STRING_LENGTH: usize = 1_000_000;

/// Word section defaults (US Letter, 1 inch margins) used when a document
/// has no explicit `w:pgSz` / `w:pgMar` values.
pub const DEFAULT_PAGE_WIDTH_TWIPS: i64 = 12240;
pub const DEFAULT_MARGIN_TWIPS: i64 = 1440;
pub const MIN_TEXT_WIDTH_TWIPS: i64 = 2000;

/// Allowed payload kind / source / host tokens.
pub const KINDS: &[&str] = &["inline", "display"];
pub const SOURCES: &[&str] = &[
    "editor",
    "word",
    "powerpoint",
    "import",
    "legacy-omml",
    "clipboard",
    "orphan",
];
pub const HOSTS: &[&str] = &["word", "powerpoint", "editor"];

/// Reconciliation states produced by [`crate::model::reconcile`].
pub const RECONCILE_IDENTICAL: &str = "identical";
pub const RECONCILE_FORMAT_ONLY: &str = "format_only";
pub const RECONCILE_EXTERNAL_EDIT: &str = "external_edit";
pub const RECONCILE_CORRUPT: &str = "corrupt";
pub const RECONCILE_MISSING: &str = "missing";
pub const RECONCILE_ORPHAN: &str = "orphan";
pub const RECONCILE_DUPLICATE: &str = "duplicate";
pub const RECONCILE_ERROR: &str = "error";

// ---------------------------------------------------------------------------
// Editor AST vocabulary
// ---------------------------------------------------------------------------

pub const ROLES: &[&str] = &[
    "variable",
    "function",
    "number",
    "text",
    "vector",
    "matrix",
    "tensor",
    "symbol",
    "operator",
    "relation",
    "open",
    "close",
    "punctuation",
    "space",
    "chem",
    "chem-state",
    "mono",
    "sans",
    "blackboard",
    "fraktur",
    "script",
];

pub const NODE_TYPES: &[&str] = &[
    "char",
    "text",
    "space",
    "template",
    "matrix",
    "pile",
    "lines",
    "row",
    "chem-structure",
    "orbital",
    "lewis",
    "accent",
    "overunder",
    "fence",
    "arrow",
    "box",
    "strike",
];

pub const TEMPLATE_NAMES: &[&str] = &[
    "frac",
    "mixed",
    "binom",
    "root",
    "longdiv",
    "scripts",
    "nary",
    "fence",
    "cases",
    "accent",
    "overunder",
    "arrow",
    "box",
    "strike",
    "space",
    "chem-formula",
    "chem-equation",
    "phantom",
    // \displaystyle, \textstyle, \scriptstyle, \scriptscriptstyle
    "style",
];

pub const SLOT_NODE_TYPES: &[&str] = &["accent", "overunder", "fence", "arrow", "box", "strike"];

pub const SPACE_WIDTHS: &[&str] = &["thin", "medium", "thick", "quad", "negthin", "custom"];

/// Node attributes that only change how an equation looks, never what it says.
pub const PRESENTATION_NODE_KEYS: &[&str] = &["color"];
pub const PRESENTATION_PROP_KEYS: &[&str] = &[
    "fill",
    "stroke",
    "border",
    "color",
    "size",
    "font",
    "opacity",
    "lineWidth",
    "padding",
    "background",
    "alignMark",
];

// ---------------------------------------------------------------------------
// Part naming
// ---------------------------------------------------------------------------

pub fn host_prefix(host: &str) -> Result<&'static str, String> {
    match host {
        "word" => Ok("word"),
        "powerpoint" => Ok("ppt"),
        _ => Err(format!("unknown host {host:?}; expected one of word, powerpoint")),
    }
}

/// `word/media/eqe_<id>.<ext>` or `ppt/media/eqe_<id>.<ext>`.
pub fn media_part_name(host: &str, eq_id: &str, ext: &str) -> Result<String, String> {
    let ext = ext.trim_start_matches('.').to_ascii_lowercase();
    if !matches!(ext.as_str(), "png" | "svg" | "emf") {
        return Err(format!("unsupported media extension {ext:?}"));
    }
    if !is_valid_id(eq_id) {
        return Err(format!("invalid equation id {eq_id:?}"));
    }
    Ok(format!("{}/media/eqe_{}.{}", host_prefix(host)?, eq_id, ext))
}

/// `word/embeddings/eqe_<id>.bin` or the PowerPoint equivalent.
pub fn embedding_part_name(host: &str, eq_id: &str) -> Result<String, String> {
    if !is_valid_id(eq_id) {
        return Err(format!("invalid equation id {eq_id:?}"));
    }
    let dir = match host {
        "word" => "word/embeddings",
        "powerpoint" => "ppt/embeddings",
        _ => return Err(format!("unknown host {host:?}; expected one of word, powerpoint")),
    };
    Ok(format!("{}/eqe_{}.bin", dir, eq_id))
}

/// True when `value` is `eq_` followed by 12 Crockford base32 characters.
pub fn is_valid_id(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.len() != 15 || !value.starts_with("eq_") {
        return false;
    }
    bytes[3..].iter().all(|b| ID_ALPHABET.contains(b))
}

/// First id found in a part name of the form `.../media/eqe_<id>.<ext>` or
/// `.../embeddings/eqe_<id>.bin`, if any.
pub fn part_name_id(part: &str) -> Option<String> {
    let (prefix, rest) = part.split_once('/')?;
    if prefix != "word" && prefix != "ppt" {
        return None;
    }
    let (dir, name) = rest.split_once('/')?;
    if dir != "media" && dir != "embeddings" {
        return None;
    }
    let base = name.strip_prefix("eqe_")?;
    let id = base.split('.').next()?.to_string();
    if !is_valid_id(&id) {
        return None;
    }
    if dir == "media" {
        let ext = base.split_once('.')?.1;
        if !matches!(ext, "png" | "svg" | "emf") {
            return None;
        }
    } else if base.split_once('.').map(|(_, e)| e) != Some("bin") {
        return None;
    }
    Some(id)
}
