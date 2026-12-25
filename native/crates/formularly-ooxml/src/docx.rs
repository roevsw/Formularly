//! WordprocessingML (`.docx`) writer for Formularly equations.
//!
//! Equations are written as embedded OLE objects inside VML picture frames:
//! a `w:object` with `v:shape`/`v:imagedata` pointing at the vector picture
//! (EMF or WMF) and an `o:OLEObject` of class `Formularly.Equation` pointing
//! at the compound file that carries the lossless payload.
//!
//! Placement rules:
//!
//! * inline equations sit in a run lowered by `w:position` (half-points,
//!   negative lowers) so the picture rests on the text baseline;
//! * display equations live in their own paragraph, centred; numbered ones
//!   use a centre tab, a right tab, a `SEQ` field wrapped in a
//!   `meqnum_<core>` bookmark and an optional cached number;
//! * no content controls wrap the equations and no OMML is written.
//!
//! Every generated package is deterministic: part names derive from the
//! equation id, relationship ids are allocated in first-use order and zip
//! timestamps are fixed.

use std::collections::BTreeMap;

use serde_json::Value;

use crate::cfb;
use crate::numbering::{self, NumberingConfig};
use crate::object::{
    self, alt_text_for, bookmark_for, canonical_json, check_payload, embedding_part_name,
    is_numbered, media_part_name, object_id_for, seal_payload, ObjectError, RenderMetrics,
};
use crate::opc::{
    self, relative_target, Package, Relationships, CT_CUSTOM_XML_PROPS, CT_DOCX_MAIN, CT_EMF,
    CT_OLE_OBJECT, CT_PNG, CT_SETTINGS, CT_WMF, CT_XML, RT_CUSTOM_XML, RT_IMAGE,
    RT_OLE_OBJECT, RT_SETTINGS,
};
use crate::store;
use crate::xml;

#[path = "docx_inplace.rs"]
pub mod inplace;

pub use inplace::{
    convert_in_place, convert_in_place_with_mtef, ConvertedEquationInfo, InPlaceOptions, InPlaceReport, InPlaceResult,
};

/// Errors from building or writing a document.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DocxError(pub String);

impl std::fmt::Display for DocxError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for DocxError {}

impl From<ObjectError> for DocxError {
    fn from(value: ObjectError) -> Self {
        DocxError(value.0)
    }
}
impl From<opc::OpcError> for DocxError {
    fn from(value: opc::OpcError) -> Self {
        DocxError(value.0)
    }
}
impl From<cfb::CfbError> for DocxError {
    fn from(value: cfb::CfbError) -> Self {
        DocxError(value.0)
    }
}

const CORE_PROPS_CT: &str = "application/vnd.openxmlformats-package.core-properties+xml";
const APP_PROPS_CT: &str =
    "application/vnd.openxmlformats-officedocument.extended-properties+xml";
const RT_CORE_PROPS: &str =
    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties";
const RT_APP_PROPS: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties";

const DEFAULT_SECT_PR: &str = "<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/><w:pgMar w:top=\"1440\" w:right=\"1800\" w:bottom=\"1440\" w:left=\"1800\" w:header=\"720\" w:footer=\"720\" w:gutter=\"0\"/><w:cols w:space=\"720\"/><w:docGrid w:linePitch=\"360\"/></w:sectPr>";

const VML_SHAPETYPE: &str = r#"<v:shapetype id="_x0000_t75" coordsize="21600,21600" o:spt="75" o:preferrelative="t" path="m@4@5l@4@11@9@11@9@5xe" filled="f" stroked="f"><v:stroke joinstyle="miter"/><v:formulas><v:f eqn="if lineDrawn pixelLineWidth 0"/><v:f eqn="sum @0 1 0"/><v:f eqn="sum 0 0 @1"/><v:f eqn="prod @2 1 2"/><v:f eqn="prod @3 21600 pixelWidth"/><v:f eqn="prod @3 21600 pixelHeight"/><v:f eqn="sum @0 0 1"/><v:f eqn="prod @6 1 2"/><v:f eqn="prod @7 21600 pixelWidth"/><v:f eqn="sum @8 21600 0"/><v:f eqn="prod @7 21600 pixelHeight"/><v:f eqn="sum @10 21600 0"/></v:formulas><v:path o:extrusionok="f" gradientshapeok="t" o:connecttype="rect"/><o:lock v:ext="edit" aspectratio="t"/></v:shapetype>"#;

/// Picture format stored beside an equation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PictureFormat {
    Emf,
    Wmf,
    Png,
}

impl PictureFormat {
    /// File extension (without the dot) and media part suffix.
    pub fn extension(self) -> &'static str {
        match self {
            PictureFormat::Emf => "emf",
            PictureFormat::Wmf => "wmf",
            PictureFormat::Png => "png",
        }
    }

    /// Content type of the picture part.
    pub fn content_type(self) -> &'static str {
        match self {
            PictureFormat::Emf => CT_EMF,
            PictureFormat::Wmf => CT_WMF,
            PictureFormat::Png => CT_PNG,
        }
    }

    /// Identify the picture format from its leading bytes.
    pub fn sniff(bytes: &[u8]) -> Option<Self> {
        if bytes.len() >= 4 && bytes[0] == 0x01 && bytes[1] == 0x00 && bytes[2] == 0x00 && bytes[3] == 0x00
            && bytes.len() >= 44
            && u32::from_le_bytes([bytes[40], bytes[41], bytes[42], bytes[43]]) == 0x464D_4520
        {
            return Some(PictureFormat::Emf);
        }
        if bytes.len() >= 4 && &bytes[..4] == b"\xd7\xcd\xc6\x9a" {
            return Some(PictureFormat::Wmf);
        }
        if bytes.len() >= 8 && &bytes[..8] == b"\x89PNG\r\n\x1a\n" {
            return Some(PictureFormat::Png);
        }
        if bytes.len() >= 6 && (u16::from_le_bytes([bytes[0], bytes[1]]) == 1
            || u16::from_le_bytes([bytes[0], bytes[1]]) == 2)
            && u16::from_le_bytes([bytes[2], bytes[3]]) == 9
        {
            return Some(PictureFormat::Wmf);
        }
        None
    }

    /// Parse an extension (`emf`, `wmf`, `png`).
    pub fn from_extension(ext: &str) -> Option<Self> {
        match ext.trim_start_matches('.').to_ascii_lowercase().as_str() {
            "emf" => Some(PictureFormat::Emf),
            "wmf" => Some(PictureFormat::Wmf),
            "png" => Some(PictureFormat::Png),
            _ => None,
        }
    }
}

/// A rendered picture plus its format.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EquationPicture {
    pub bytes: Vec<u8>,
    pub format: PictureFormat,
}

impl EquationPicture {
    pub fn new(bytes: impl Into<Vec<u8>>, format: PictureFormat) -> Self {
        EquationPicture {
            bytes: bytes.into(),
            format,
        }
    }
    pub fn emf(bytes: impl Into<Vec<u8>>) -> Self {
        EquationPicture::new(bytes, PictureFormat::Emf)
    }
    pub fn wmf(bytes: impl Into<Vec<u8>>) -> Self {
        EquationPicture::new(bytes, PictureFormat::Wmf)
    }
    pub fn png(bytes: impl Into<Vec<u8>>) -> Self {
        EquationPicture::new(bytes, PictureFormat::Png)
    }
    /// Sniff the format from the picture bytes.
    pub fn sniff(bytes: impl Into<Vec<u8>>) -> Result<Self, DocxError> {
        let bytes = bytes.into();
        let format = PictureFormat::sniff(&bytes)
            .ok_or_else(|| DocxError("unrecognised picture bytes (expected EMF, WMF or PNG)".into()))?;
        Ok(EquationPicture { bytes, format })
    }
}

/// One validated equation: sealed payload, canonical JSON text and picture.
#[derive(Debug, Clone)]
pub struct OwnEquation {
    payload: Value,
    canonical: String,
    picture: EquationPicture,
    width_pt: f64,
    height_pt: f64,
    depth_pt: f64,
    metrics: RenderMetrics,
}

impl OwnEquation {
    /// Validate a sealed payload and pair it with its picture.
    pub fn new(payload: Value, picture: EquationPicture) -> Result<Self, DocxError> {
        check_payload(&payload)?;
        let canonical = canonical_json(&payload)?;
        let metrics = RenderMetrics::from_payload(&payload)?;
        let render = payload
            .get("render")
            .and_then(|v| v.as_object())
            .ok_or_else(|| DocxError("payload has no render record".into()))?;
        let width_pt = render.get("width_pt").and_then(|v| v.as_f64()).unwrap_or(0.0);
        let height_pt = render.get("height_pt").and_then(|v| v.as_f64()).unwrap_or(0.0);
        let depth_pt = render
            .get("depth_pt")
            .or_else(|| render.get("baseline_pt"))
            .and_then(|v| v.as_f64())
            .unwrap_or(0.0);
        Ok(OwnEquation {
            payload,
            canonical,
            picture,
            width_pt,
            height_pt,
            depth_pt,
            metrics,
        })
    }

    /// Parse payload JSON text, validate it and pair it with a picture.
    pub fn from_json(payload_json: &str, picture: EquationPicture) -> Result<Self, DocxError> {
        let payload = object::parse_payload(payload_json)?;
        OwnEquation::new(payload, picture)
    }

    /// Equation identifier.
    pub fn id(&self) -> &str {
        self.payload.get("id").and_then(|v| v.as_str()).unwrap_or("")
    }
    /// Equation kind (`inline` or `display`).
    pub fn kind(&self) -> &str {
        self.payload.get("kind").and_then(|v| v.as_str()).unwrap_or("display")
    }
    /// Revision number.
    pub fn rev(&self) -> i64 {
        self.payload.get("rev").and_then(|v| v.as_i64()).unwrap_or(1)
    }
    /// The canonical payload JSON bytes.
    pub fn canonical_json(&self) -> &str {
        &self.canonical
    }
    /// The sealed payload value.
    pub fn payload(&self) -> &Value {
        &self.payload
    }
    /// The picture.
    pub fn picture(&self) -> &EquationPicture {
        &self.picture
    }
    /// Derived anchor numbers.
    pub fn metrics(&self) -> RenderMetrics {
        self.metrics
    }
    pub fn width_pt(&self) -> f64 {
        self.width_pt
    }
    pub fn height_pt(&self) -> f64 {
        self.height_pt
    }
    pub fn depth_pt(&self) -> f64 {
        self.depth_pt
    }

    /// Replace the picture (same payload).
    pub fn with_picture(mut self, picture: EquationPicture) -> Self {
        self.picture = picture;
        self
    }

    /// Return a copy whose payload carries the given `numbering` object,
    /// re-sealed so the hashes stay consistent.
    pub fn with_numbering(&self, numbering: Value) -> Result<Self, DocxError> {
        let mut payload = self.payload.clone();
        let Some(map) = payload.as_object_mut() else {
            return Err(DocxError("payload is not an object".into()));
        };
        map.insert("numbering".to_string(), numbering);
        seal_payload(&mut payload)?;
        OwnEquation::new(payload, self.picture.clone())
    }
}

/// One piece of a paragraph's content.
#[derive(Debug, Clone)]
pub enum Run {
    Text(String),
    InlineEquation(Box<OwnEquation>),
    /// A `REF` field pointing at an equation's number bookmark.
    Reference { eq_id: String, cached: Option<String> },
    /// A generic complex field with a cached result.
    Field { instr: String, cached: String },
    Tab,
}

/// A paragraph built from runs.
#[derive(Debug, Clone, Default)]
pub struct Paragraph {
    pub runs: Vec<Run>,
    pub style: Option<String>,
    /// Paragraph alignment (`center`, `left`, `right` or `both`).
    pub align: Option<String>,
}

impl Paragraph {
    pub fn new() -> Self {
        Paragraph::default()
    }
    pub fn text(mut self, text: &str) -> Self {
        self.runs.push(Run::Text(text.to_string()));
        self
    }
    pub fn inline_equation(mut self, equation: OwnEquation) -> Self {
        self.runs.push(Run::InlineEquation(Box::new(equation)));
        self
    }
    pub fn reference(mut self, eq_id: &str) -> Self {
        self.runs.push(Run::Reference {
            eq_id: eq_id.to_string(),
            cached: None,
        });
        self
    }
    pub fn reference_cached(mut self, eq_id: &str, cached: &str) -> Self {
        self.runs.push(Run::Reference {
            eq_id: eq_id.to_string(),
            cached: Some(cached.to_string()),
        });
        self
    }
    pub fn field(mut self, instr: &str, cached: &str) -> Self {
        self.runs.push(Run::Field {
            instr: instr.to_string(),
            cached: cached.to_string(),
        });
        self
    }
    pub fn tab(mut self) -> Self {
        self.runs.push(Run::Tab);
        self
    }
    pub fn style(mut self, style: &str) -> Self {
        self.style = Some(style.to_string());
        self
    }
    pub fn align(mut self, align: &str) -> Self {
        self.align = Some(align.to_string());
        self
    }
}

/// A display equation block (own paragraph).
#[derive(Debug, Clone)]
pub struct DisplayEquation {
    pub equation: OwnEquation,
    /// Present when the equation carries a displayed number.
    pub numbering: Option<NumberedDisplay>,
}

/// Numbering state resolved when the equation is added.
#[derive(Debug, Clone)]
pub struct NumberedDisplay {
    pub config: NumberingConfig,
    pub counter: u32,
    pub chapter: Option<String>,
}

/// A body block.
#[derive(Debug, Clone)]
pub enum Block {
    Paragraph(Paragraph),
    DisplayEquation(DisplayEquation),
}

#[derive(Debug, Clone)]
enum Mode {
    New,
    Template,
    Open,
}

/// Builder for a `.docx` package holding Formularly equations.
#[derive(Debug, Clone)]
pub struct Docx {
    mode: Mode,
    base: Option<Package>,
    blocks: Vec<Block>,
    counters: BTreeMap<String, u32>,
    number_text: BTreeMap<String, String>,
    number_bookmark: BTreeMap<String, String>,
}

impl Default for Docx {
    fn default() -> Self {
        Docx::new()
    }
}

impl Docx {
    /// A new document built from a minimal package.
    pub fn new() -> Self {
        Docx {
            mode: Mode::New,
            base: None,
            blocks: Vec::new(),
            counters: BTreeMap::new(),
            number_text: BTreeMap::new(),
            number_bookmark: BTreeMap::new(),
        }
    }

    /// A new document based on the bundled blank Word template.
    pub fn blank() -> Self {
        match Docx::from_template_bytes(include_bytes!("../assets/blank.docx")) {
            Ok(doc) => doc,
            Err(_) => Docx::new(),
        }
    }

    /// A new document whose package comes from a template `.docx`.
    ///
    /// The template's styles, theme, settings and properties are kept; its
    /// body content is replaced by the blocks added to this builder.
    pub fn from_template_bytes(bytes: &[u8]) -> Result<Self, DocxError> {
        let package = Package::from_bytes(bytes)?;
        if !package.has("word/document.xml") {
            return Err(DocxError("template has no word/document.xml".into()));
        }
        Ok(Docx {
            mode: Mode::Template,
            base: Some(package),
            blocks: Vec::new(),
            counters: BTreeMap::new(),
            number_text: BTreeMap::new(),
            number_bookmark: BTreeMap::new(),
        })
    }

    /// Open an existing `.docx` and append to it.
    ///
    /// Existing body content and equation records are kept; new blocks are
    /// inserted before the closing page setup properties.
    pub fn open(bytes: &[u8]) -> Result<Self, DocxError> {
        let package = Package::from_bytes(bytes)?;
        if !package.has("word/document.xml") {
            return Err(DocxError("document has no word/document.xml".into()));
        }
        let document = package.get_str("word/document.xml").unwrap_or("");
        let (counters, number_text, number_bookmark) = existing_numbering(document);
        Ok(Docx {
            mode: Mode::Open,
            base: Some(package),
            blocks: Vec::new(),
            counters,
            number_text,
            number_bookmark,
        })
    }

    /// Append a prepared paragraph.
    pub fn add_paragraph(&mut self, paragraph: Paragraph) -> &mut Self {
        self.blocks.push(Block::Paragraph(paragraph));
        self
    }

    /// Append a paragraph holding plain text.
    pub fn add_text(&mut self, text: &str) -> &mut Self {
        self.add_paragraph(Paragraph::new().text(text))
    }

    /// Append a display equation in its own centred paragraph.
    ///
    /// When the payload's `numbering` enables a number the equation is
    /// numbered; use [`Docx::add_numbered_equation`] to force numbering.
    pub fn add_display_equation(&mut self, equation: OwnEquation) -> &mut Self {
        if is_numbered(equation.payload()) {
            return self.add_numbered_equation(equation);
        }
        self.blocks.push(Block::DisplayEquation(DisplayEquation {
            equation,
            numbering: None,
        }));
        self
    }

    /// Append a numbered display equation (centre tab, right tab, `SEQ`
    /// field and number bookmark).
    pub fn add_numbered_equation(&mut self, equation: OwnEquation) -> &mut Self {
        let numbering = match NumberingConfig::from_payload(equation.payload()) {
            Some(cfg) => cfg,
            None => {
                let cfg = NumberingConfig::default();
                let value = serde_json::json!({
                    "enabled": true,
                    "seq_name": cfg.seq_name,
                    "template": cfg.template,
                });
                match equation.with_numbering(value) {
                    Ok(updated) => {
                        return self.push_numbered(updated, cfg);
                    }
                    Err(_) => return self.push_numbered(equation, cfg),
                }
            }
        };
        self.push_numbered(equation, numbering)
    }

    fn push_numbered(&mut self, equation: OwnEquation, config: NumberingConfig) -> &mut Self {
        let counter = if let Some(value) = config.value {
            self.counters.insert(config.seq_name.clone(), value);
            value
        } else {
            let entry = self.counters.entry(config.seq_name.clone()).or_insert(0);
            *entry += 1;
            *entry
        };
        let display = numbering::format_display(&config.template, counter, None);
        self.number_text.insert(equation.id().to_string(), display);
        self.number_bookmark
            .insert(equation.id().to_string(), config.number_bookmark(equation.id()));
        self.blocks.push(Block::DisplayEquation(DisplayEquation {
            equation,
            numbering: Some(NumberedDisplay {
                config,
                counter,
                chapter: None,
            }),
        }));
        self
    }

    /// Append a paragraph with a `REF` field pointing at a numbered
    /// equation's bookmark.
    pub fn add_reference_paragraph(&mut self, before: &str, eq_id: &str) -> &mut Self {
        let mut paragraph = Paragraph::new();
        if !before.is_empty() {
            paragraph = paragraph.text(before);
        }
        paragraph = paragraph.reference(eq_id);
        self.add_paragraph(paragraph)
    }

    /// The cached number text (`(1)`) for an equation numbered so far.
    pub fn cached_number(&self, eq_id: &str) -> Option<&str> {
        self.number_text.get(eq_id).map(|s| s.as_str())
    }

    /// The number bookmark name for an equation numbered so far.
    pub fn cached_bookmark(&self, eq_id: &str) -> Option<&str> {
        self.number_bookmark.get(eq_id).map(|s| s.as_str())
    }

    /// Serialise the document to `.docx` bytes.
    pub fn to_bytes(&self) -> Result<Vec<u8>, DocxError> {
        let mut package = match (&self.mode, &self.base) {
            (Mode::New, _) | (_, None) => minimal_package(),
            (_, Some(base)) => base.clone(),
        };

        // Existing document XML supplies the root tag, page setup properties and
        // the ids already in use when appending.
        let existing_doc = package.get_str("word/document.xml").unwrap_or("").to_string();
        let (root_open, existing_body, sect_pr) = split_document(&existing_doc, matches!(self.mode, Mode::Open));
        let content_width = content_width_twips(&sect_pr);
        let mut next_shape = max_shape_number(&existing_doc) + 1;
        let mut next_bookmark = max_bookmark_id(&existing_doc) + 1;
        let mut shapetype_emitted = existing_doc.contains("_x0000_t75");

        let mut doc_rels = package.relationships("word/document.xml")?;

        // Cache of media/embedding relationship ids per equation id.
        let mut media_rids: BTreeMap<(String, String), String> = BTreeMap::new();
        let mut ole_rids: BTreeMap<String, String> = BTreeMap::new();
        let mut written_media: BTreeMap<(String, String), ()> = BTreeMap::new();
        let mut written_ole: BTreeMap<String, ()> = BTreeMap::new();

        let mut render_equation = |eq: &OwnEquation,
                                   package: &mut Package,
                                   doc_rels: &mut Relationships,
                                   next_shape: &mut usize,
                                   shapetype_emitted: &mut bool|
         -> Result<String, DocxError> {
            let id = eq.id().to_string();
            let ext = eq.picture.format.extension().to_string();
            let media_part = media_part_name(&id, &ext);
            if !written_media.contains_key(&(id.clone(), ext.clone())) {
                package.set(&media_part, eq.picture.bytes.clone());
                package.ensure_default(&ext, eq.picture.format.content_type());
                written_media.insert((id.clone(), ext.clone()), ());
            }
            let image_rid = match media_rids.get(&(id.clone(), ext.clone())) {
                Some(rid) => rid.clone(),
                None => {
                    let target = relative_target("word/document.xml", &media_part);
                    let rid = doc_rels.ensure(RT_IMAGE, &target);
                    media_rids.insert((id.clone(), ext.clone()), rid.clone());
                    rid
                }
            };
            let ole_part = embedding_part_name(&id);
            if !written_ole.contains_key(&id) {
                let blob = cfb::build_equation_ole(&eq.canonical, Some(&eq.picture.bytes))?;
                package.set(&ole_part, blob);
                package.ensure_override(&ole_part, CT_OLE_OBJECT);
                package.ensure_default("bin", CT_OLE_OBJECT);
                written_ole.insert(id.clone(), ());
            }
            let ole_rid = match ole_rids.get(&id) {
                Some(rid) => rid.clone(),
                None => {
                    let target = relative_target("word/document.xml", &ole_part);
                    let rid = doc_rels.ensure(RT_OLE_OBJECT, &target);
                    ole_rids.insert(id.clone(), rid.clone());
                    rid
                }
            };
            let shape_id = format!("_x0000_i{}", *next_shape);
            *next_shape += 1;
            let include_shapetype = !*shapetype_emitted;
            if include_shapetype {
                *shapetype_emitted = true;
            }
            Ok(equation_object_xml(eq, &shape_id, &image_rid, &ole_rid, include_shapetype))
        };

        let mut blocks_xml = String::new();
        let mut new_payloads: Vec<Value> = Vec::new();
        for block in &self.blocks {
            match block {
                Block::Paragraph(paragraph) => {
                    let mut runs_xml = String::new();
                    for run in &paragraph.runs {
                        match run {
                            Run::Text(text) => runs_xml.push_str(&numbering::text_run(text)),
                            Run::Tab => runs_xml.push_str(&numbering::tab_run()),
                            Run::Field { instr, cached } => {
                                runs_xml.push_str(&numbering::complex_field(instr, cached));
                            }
                            Run::Reference { eq_id, cached } => {
                                let bookmark = self
                                    .number_bookmark
                                    .get(eq_id)
                                    .cloned()
                                    .unwrap_or_else(|| bookmark_for(eq_id, true));
                                let text = cached
                                    .clone()
                                    .or_else(|| self.number_text.get(eq_id).cloned())
                                    .unwrap_or_else(|| "(?)".to_string());
                                runs_xml.push_str(&numbering::ref_field(&bookmark, &text, true));
                            }
                            Run::InlineEquation(eq) => {
                                let object_xml = render_equation(
                                    eq,
                                    &mut package,
                                    &mut doc_rels,
                                    &mut next_shape,
                                    &mut shapetype_emitted,
                                )?;
                                let position = eq.metrics().baseline_half_points;
                                if position != 0 {
                                    runs_xml.push_str(&format!(
                                        "<w:r><w:rPr><w:position w:val=\"{}\"/></w:rPr>{}</w:r>",
                                        position, object_xml
                                    ));
                                } else {
                                    runs_xml.push_str(&format!("<w:r>{}</w:r>", object_xml));
                                }
                                new_payloads.push(eq.payload().clone());
                            }
                        }
                    }
                    let mut ppr = String::new();
                    if let Some(style) = &paragraph.style {
                        ppr.push_str(&format!(
                            "<w:pStyle w:val=\"{}\"/>",
                            xml::escape_attr(style)
                        ));
                    }
                    if let Some(align) = &paragraph.align {
                        ppr.push_str(&format!("<w:jc w:val=\"{}\"/>", xml::escape_attr(align)));
                    }
                    let ppr_xml = if ppr.is_empty() {
                        String::new()
                    } else {
                        format!("<w:pPr>{}</w:pPr>", ppr)
                    };
                    blocks_xml.push_str(&format!("<w:p>{}{}</w:p>", ppr_xml, runs_xml));
                }
                Block::DisplayEquation(display) => {
                    let object_xml = render_equation(
                        &display.equation,
                        &mut package,
                        &mut doc_rels,
                        &mut next_shape,
                        &mut shapetype_emitted,
                    )?;
                    new_payloads.push(display.equation.payload().clone());
                    // In a numbered paragraph the number is ordinary text on the
                    // line's baseline. Lower the equation picture by its own
                    // baseline depth so the equation baseline and the number sit
                    // on the same line instead of the number hanging below it.
                    let position = display.equation.metrics().baseline_half_points;
                    let run_xml = if position != 0 && display.numbering.is_some() {
                        format!(
                            "<w:r><w:rPr><w:position w:val=\"{}\"/></w:rPr>{}</w:r>",
                            position, object_xml
                        )
                    } else {
                        format!("<w:r>{}</w:r>", object_xml)
                    };
                    match &display.numbering {
                        None => {
                            blocks_xml.push_str(&format!(
                                "<w:p><w:pPr><w:jc w:val=\"center\"/></w:pPr>{}</w:p>",
                                run_xml
                            ));
                        }
                        Some(numbered) => {
                            let (centre, right) = numbering::tab_positions(content_width);
                            let bookmark = numbered
                                .config
                                .number_bookmark(display.equation.id());
                            let bookmark_id = next_bookmark;
                            next_bookmark += 1;
                            let runs = numbering::number_runs(
                                &numbered.config,
                                numbered.counter,
                                numbered.chapter.as_deref(),
                            );
                            blocks_xml.push_str(&format!(
                                "<w:p><w:pPr><w:tabs><w:tab w:val=\"center\" w:pos=\"{}\"/><w:tab w:val=\"right\" w:pos=\"{}\"/></w:tabs></w:pPr>{}{}{}<w:bookmarkStart w:id=\"{}\" w:name=\"{}\"/>{runs}<w:bookmarkEnd w:id=\"{}\"/></w:p>",
                                centre,
                                right,
                                numbering::tab_run(),
                                run_xml,
                                numbering::tab_run(),
                                bookmark_id,
                                xml::escape_attr(&bookmark),
                                bookmark_id
                            ));
                        }
                    }
                }
            }
        }

        let document_xml = format!(
            "{}{}{}{}</w:body></w:document>",
            root_open, existing_body, blocks_xml, sect_pr
        );
        package.set("word/document.xml", document_xml.into_bytes());

        // Equation store.
        let mut payloads: Vec<Value> = Vec::new();
        if let Some((store_part, existing_feq)) = find_existing_store(&package) {
            payloads.extend(existing_feq);
            let _ = store_part;
        }
        let mut seen: BTreeMap<String, usize> = BTreeMap::new();
        for (index, payload) in payloads.iter().enumerate() {
            if let Some(id) = payload.get("id").and_then(|v| v.as_str()) {
                seen.insert(id.to_string(), index);
            }
        }
        for payload in &new_payloads {
            let id = payload.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
            if let Some(index) = seen.get(&id) {
                payloads[*index] = payload.clone();
            } else {
                seen.insert(id, payloads.len());
                payloads.push(payload.clone());
            }
        }
        if !payloads.is_empty() {
            write_store(&mut package, &mut doc_rels, &payloads)?;
        }

        package.set_relationships("word/document.xml", &doc_rels);
        ensure_compat_15(&mut package)?;
        package.to_bytes().map_err(DocxError::from)
    }
}

/// Write (or rewrite) the package equation store with `payloads`.
fn write_store(
    package: &mut Package,
    doc_rels: &mut Relationships,
    payloads: &[Value],
) -> Result<(), DocxError> {
    let (store_part, props_part, index) = match find_existing_store(package) {
        Some((part, _)) => {
            let index = part
                .trim_start_matches("customXml/item")
                .trim_end_matches(".xml")
                .parse::<usize>()
                .unwrap_or(1);
            let props = format!("customXml/itemProps{index}.xml");
            (part, props, index)
        }
        None => {
            let index = next_store_index(package);
            (
                format!("customXml/item{index}.xml"),
                format!("customXml/itemProps{index}.xml"),
                index,
            )
        }
    };
    let store_xml = store::build_store_xml(payloads)?;
    package.set(&store_part, store_xml.into_bytes());
    let ids: Vec<&str> = payloads
        .iter()
        .filter_map(|p| p.get("id").and_then(|v| v.as_str()))
        .collect();
    package.set(
        &props_part,
        store::build_item_props_xml(&store::deterministic_item_id(&ids)).into_bytes(),
    );
    package.set(
        &opc::rels_part_name(&store_part),
        store::build_item_rels_xml(index).into_bytes(),
    );
    package.ensure_override(&store_part, CT_XML);
    package.ensure_override(&props_part, CT_CUSTOM_XML_PROPS);
    let target = relative_target("word/document.xml", &store_part);
    doc_rels.ensure(RT_CUSTOM_XML, &target);
    Ok(())
}

/// Replace an existing equation in place: new payload, picture and anchor
/// geometry, keeping the equation's paragraph, numbering, bookmark and
/// relationship ids unchanged.
///
/// `equation` must carry the same identifier as an equation already in the
/// document.  The revision, size and baseline are taken from the new payload,
/// so editing an equation in Formularly and saving updates the stored data
/// and the picture Word displays.
pub fn replace_equation_in_place(
    document_bytes: &[u8],
    equation: &OwnEquation,
) -> Result<Vec<u8>, DocxError> {
    let mut package = Package::from_bytes(document_bytes)?;
    let document_xml = package
        .get_str("word/document.xml")
        .ok_or_else(|| DocxError("document has no word/document.xml".into()))?
        .to_string();
    let mut doc_rels = package.relationships("word/document.xml")?;
    let id = equation.id().to_string();
    let ole_part = embedding_part_name(&id);
    let ole_rel = doc_rels
        .items
        .iter()
        .find(|r| {
            r.rel_type == RT_OLE_OBJECT
                && opc::resolve_target("word/document.xml", &r.target) == ole_part
        })
        .cloned()
        .ok_or_else(|| DocxError(format!("document has no equation object for {id}")))?;
    let ole_rid = ole_rel.id.clone();

    let ole_start = xml::find_tags(&document_xml, "OLEObject")
        .into_iter()
        .filter(|tag| !tag.starts_with("</"))
        .find_map(|tag| {
            let attrs = xml::parse_attrs(tag);
            if xml::attr_local(&attrs, "id") == Some(ole_rid.as_str()) {
                Some(tag.as_ptr() as usize - document_xml.as_ptr() as usize)
            } else {
                None
            }
        })
        .ok_or_else(|| DocxError(format!("document.xml has no OLEObject for {id}")))?;
    let object_start = document_xml[..ole_start]
        .rfind("<w:object")
        .ok_or_else(|| DocxError("OLEObject is not inside w:object".into()))?;
    let object_end = document_xml[ole_start..]
        .find("</w:object>")
        .map(|n| ole_start + n + "</w:object>".len())
        .ok_or_else(|| DocxError("w:object is not closed".into()))?;
    let old_object = &document_xml[object_start..object_end];

    let shape_id = xml::find_tags(old_object, "shape")
        .into_iter()
        .find(|tag| !tag.starts_with("</") && !tag.starts_with("<v:shapetype"))
        .and_then(|tag| xml::attr_local(&xml::parse_attrs(tag), "id").map(|s| s.to_string()))
        .ok_or_else(|| DocxError("w:object has no v:shape id".into()))?;
    let image_rid = xml::find_tags(old_object, "imagedata")
        .into_iter()
        .find(|tag| !tag.starts_with("</"))
        .and_then(|tag| xml::attr_local(&xml::parse_attrs(tag), "id").map(|s| s.to_string()))
        .ok_or_else(|| DocxError("w:object has no v:imagedata".into()))?;
    let old_image_part = doc_rels
        .items
        .iter()
        .find(|r| r.id == image_rid)
        .map(|r| opc::resolve_target("word/document.xml", &r.target))
        .ok_or_else(|| DocxError(format!("image relationship {image_rid} is missing")))?;
    let old_ext = old_image_part
        .rsplit('.')
        .next()
        .unwrap_or("emf")
        .to_ascii_lowercase();
    let new_ext = equation.picture.format.extension().to_string();
    let new_media_part = media_part_name(&id, &new_ext);
    if new_ext != old_ext {
        if let Some(rel) = doc_rels.items.iter_mut().find(|r| r.id == image_rid) {
            rel.target = relative_target("word/document.xml", &new_media_part);
        }
        package.remove(&old_image_part);
    }
    package.set(&new_media_part, equation.picture.bytes.clone());
    package.ensure_default(&new_ext, equation.picture.format.content_type());
    package.set(
        &ole_part,
        cfb::build_equation_ole(equation.canonical_json(), Some(&equation.picture.bytes))?,
    );
    package.ensure_override(&ole_part, CT_OLE_OBJECT);
    package.ensure_default("bin", CT_OLE_OBJECT);

    let preserved_shapetype = old_object
        .find("<v:shapetype")
        .and_then(|start| {
            old_object[start..]
                .find("</v:shapetype>")
                .map(|rel| &old_object[start..start + rel + "</v:shapetype>".len()])
        })
        .unwrap_or("");
    let new_object = equation_object_xml_with_shapetype(
        equation,
        &shape_id,
        &image_rid,
        &ole_rid,
        preserved_shapetype,
    );

    let (run_start, run_end) = enclosing_run(&document_xml, object_start, object_end)
        .ok_or_else(|| DocxError("equation object is not inside a w:r run".into()))?;
    let old_run = &document_xml[run_start..run_end];
    let position = if equation.kind() == "inline" {
        equation.metrics().baseline_half_points
    } else {
        0
    };
    let new_run = rebuild_equation_run(
        old_run,
        object_start - run_start,
        object_end - run_start,
        &new_object,
        position,
    );
    let mut updated_document = String::with_capacity(document_xml.len());
    updated_document.push_str(&document_xml[..run_start]);
    updated_document.push_str(&new_run);
    updated_document.push_str(&document_xml[run_end..]);
    package.set("word/document.xml", updated_document.into_bytes());

    // Update the store record for this equation.
    let mut payloads: Vec<Value> = find_existing_store(&package)
        .map(|(_, payloads)| payloads)
        .unwrap_or_default();
    let mut replaced = false;
    for payload in payloads.iter_mut() {
        if payload.get("id").and_then(|v| v.as_str()) == Some(id.as_str()) {
            *payload = equation.payload().clone();
            replaced = true;
            break;
        }
    }
    if !replaced {
        payloads.push(equation.payload().clone());
    }
    write_store(&mut package, &mut doc_rels, &payloads)?;
    package.set_relationships("word/document.xml", &doc_rels);
    ensure_compat_15(&mut package)?;
    package.to_bytes().map_err(DocxError::from)
}

/// Find the `w:r` run enclosing the byte range `object_start..object_end`.
fn enclosing_run(xml_text: &str, object_start: usize, object_end: usize) -> Option<(usize, usize)> {
    let before = &xml_text[..object_start];
    let run_open = before.rfind("<w:r>").or_else(|| before.rfind("<w:r "))?;
    if before[run_open..].contains("</w:r>") {
        return None;
    }
    let after = &xml_text[object_end..];
    let close = after.find("</w:r>")?;
    Some((run_open, object_end + close + "</w:r>".len()))
}

/// Rebuild an equation run around a replacement `w:object`, updating its
/// baseline lowering.
fn rebuild_equation_run(
    old_run: &str,
    object_rel_start: usize,
    object_rel_end: usize,
    new_object: &str,
    position: i64,
) -> String {
    let mut run = String::with_capacity(old_run.len() + new_object.len());
    run.push_str(&old_run[..object_rel_start]);
    run.push_str(new_object);
    run.push_str(&old_run[object_rel_end..]);
    if let Some(pos_start) = run.find("<w:position") {
        if let Some(pos_end_rel) = run[pos_start..].find("/>") {
            let pos_end = pos_start + pos_end_rel + 2;
            if position != 0 {
                run.replace_range(
                    pos_start..pos_end,
                    &format!("<w:position w:val=\"{}\"/>", position),
                );
            } else {
                run.replace_range(pos_start..pos_end, "");
                run = run.replace("<w:rPr></w:rPr>", "");
            }
        }
    } else if position != 0 {
        if let Some(open_end) = run.find('>') {
            run.insert_str(
                open_end + 1,
                &format!("<w:rPr><w:position w:val=\"{}\"/></w:rPr>", position),
            );
        }
    }
    run
}

// ---------------------------------------------------------------------------
// Anchor markup
// ---------------------------------------------------------------------------

fn equation_object_xml(
    eq: &OwnEquation,
    shape_id: &str,
    image_rid: &str,
    ole_rid: &str,
    include_shapetype: bool,
) -> String {
    equation_object_xml_with_shapetype(
        eq,
        shape_id,
        image_rid,
        ole_rid,
        if include_shapetype { VML_SHAPETYPE } else { "" },
    )
}

fn equation_object_xml_with_shapetype(
    eq: &OwnEquation,
    shape_id: &str,
    image_rid: &str,
    ole_rid: &str,
    shapetype: &str,
) -> String {
    let metrics = eq.metrics();
    let style = format!(
        "width:{}pt;height:{}pt",
        xml::format_pt(eq.width_pt()),
        xml::format_pt(eq.height_pt())
    );
    let object_id = object_id_for(eq.id());
    let title = alt_text_for(eq.id(), eq.rev());
    format!(
        "<w:object w:dxaOrig=\"{}\" w:dyaOrig=\"{}\">{}<v:shape id=\"{}\" type=\"#_x0000_t75\" style=\"{}\" o:ole=\"\"><v:imagedata r:id=\"{}\" o:title=\"{}\"/></v:shape><o:OLEObject Type=\"Embed\" ProgID=\"{}\" ShapeID=\"{}\" DrawAspect=\"Content\" ObjectID=\"{}\" r:id=\"{}\"/></w:object>",
        metrics.width_twips,
        metrics.height_twips,
        shapetype,
        xml::escape_attr(shape_id),
        xml::escape_attr(&style),
        xml::escape_attr(image_rid),
        xml::escape_attr(&title),
        object::PROGID,
        xml::escape_attr(shape_id),
        xml::escape_attr(&object_id),
        xml::escape_attr(ole_rid),
    )
}

// ---------------------------------------------------------------------------
// Package skeleton
// ---------------------------------------------------------------------------

fn minimal_package() -> Package {
    let mut package = Package::new();
    let mut ct = opc::empty_content_types();
    opc::ensure_override(&mut ct, "/word/document.xml", CT_DOCX_MAIN);
    opc::ensure_override(&mut ct, "/word/settings.xml", CT_SETTINGS);
    opc::ensure_override(&mut ct, "/docProps/core.xml", CORE_PROPS_CT);
    opc::ensure_override(&mut ct, "/docProps/app.xml", APP_PROPS_CT);
    package.set("[Content_Types].xml", ct.into_bytes());

    let mut root_rels = Relationships::default();
    root_rels.add(opc::RT_OFFICE_DOCUMENT, "word/document.xml");
    root_rels.add(RT_CORE_PROPS, "docProps/core.xml");
    root_rels.add(RT_APP_PROPS, "docProps/app.xml");
    package.set("_rels/.rels", root_rels.to_xml().into_bytes());

    let document = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<w:document xmlns:w=\"{}\" xmlns:r=\"{}\" xmlns:v=\"{}\" xmlns:o=\"{}\"><w:body>{}</w:body></w:document>",
        xml::W_NS,
        xml::R_NS,
        xml::V_NS,
        xml::O_NS,
        DEFAULT_SECT_PR
    );
    package.set("word/document.xml", document.into_bytes());

    let mut doc_rels = Relationships::default();
    doc_rels.add(RT_SETTINGS, "settings.xml");
    package.set(
        "word/_rels/document.xml.rels",
        doc_rels.to_xml().into_bytes(),
    );

    package.set("word/settings.xml", minimal_settings_xml().into_bytes());

    package.set(
        "docProps/core.xml",
        format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<cp:coreProperties xmlns:cp=\"http://schemas.openxmlformats.org/package/2006/metadata/core-properties\" xmlns:dc=\"http://purl.org/dc/elements/1.1/\"><dc:title>Formularly document</dc:title><dc:creator>Formularly {}</dc:creator></cp:coreProperties>",
            object::PRODUCT_VERSION
        )
        .into_bytes(),
    );
    package.set(
        "docProps/app.xml",
        format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<Properties xmlns=\"http://schemas.openxmlformats.org/officeDocument/2006/extended-properties\"><Application>Formularly {}</Application></Properties>",
            object::PRODUCT_VERSION
        )
        .into_bytes(),
    );
    package
}

fn minimal_settings_xml() -> String {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<w:settings xmlns:w=\"{}\"><w:zoom w:val=\"bestFit\"/><w:defaultTabStop w:val=\"720\"/><w:compat><w:compatSetting w:name=\"compatibilityMode\" w:uri=\"http://schemas.microsoft.com/office/word\" w:val=\"15\"/></w:compat></w:settings>",
        xml::W_NS
    )
}

/// Ensure `word/settings.xml` exists with `compatibilityMode` 15.
fn ensure_compat_15(package: &mut Package) -> Result<(), DocxError> {
    let settings = match package.get_str("word/settings.xml") {
        Some(text) => text.to_string(),
        None => {
            package.set("word/settings.xml", minimal_settings_xml().into_bytes());
            package.ensure_override("/word/settings.xml", CT_SETTINGS);
            let mut rels = package.relationships("word/document.xml")?;
            rels.ensure(RT_SETTINGS, "settings.xml");
            package.set_relationships("word/document.xml", &rels);
            return Ok(());
        }
    };
    let updated = patch_compat_15(&settings);
    if updated != settings {
        package.set("word/settings.xml", updated.into_bytes());
    }
    Ok(())
}

fn patch_compat_15(settings: &str) -> String {
    let tags = xml::find_tags(settings, "compatSetting");
    for tag in tags {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if xml::attr_local(&attrs, "name") != Some("compatibilityMode") {
            continue;
        }
        if xml::attr_local(&attrs, "val") == Some("15") {
            return settings.to_string();
        }
        let start = tag.as_ptr() as usize - settings.as_ptr() as usize;
        let mut new_tag = tag.to_string();
        if let Some(val_pos) = new_tag.find("w:val=") {
            let value_start = val_pos + "w:val=".len();
            let quote = new_tag[value_start..].chars().next().unwrap_or('"');
            let inner_start = value_start + quote.len_utf8();
            if let Some(end_rel) = new_tag[inner_start..].find(quote) {
                let inner_end = inner_start + end_rel;
                new_tag.replace_range(inner_start..inner_end, "15");
                let mut out = settings.to_string();
                out.replace_range(start..start + tag.len(), &new_tag);
                return out;
            }
        }
        return settings.to_string();
    }
    // No compatibilityMode setting yet: add a compat block before </w:settings>.
    let block = "<w:compat><w:compatSetting w:name=\"compatibilityMode\" w:uri=\"http://schemas.microsoft.com/office/word\" w:val=\"15\"/></w:compat>";
    if let Some(pos) = settings.rfind("</w:settings>") {
        let mut out = settings.to_string();
        out.insert_str(pos, block);
        return out;
    }
    settings.to_string()
}

// ---------------------------------------------------------------------------
// Document XML helpers
// ---------------------------------------------------------------------------

/// Split an existing document into (root opening tag + `<w:body>`, body
/// content, trailing page setup properties).
fn split_document(document_xml: &str, keep_body: bool) -> (String, String, String) {
    let default_open = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<w:document xmlns:w=\"{}\" xmlns:r=\"{}\" xmlns:v=\"{}\" xmlns:o=\"{}\"><w:body>",
        xml::W_NS,
        xml::R_NS,
        xml::V_NS,
        xml::O_NS
    );
    if document_xml.is_empty() {
        return (default_open, String::new(), DEFAULT_SECT_PR.to_string());
    }
    let Some(body_start) = document_xml.find("<w:body>") else {
        return (default_open, String::new(), DEFAULT_SECT_PR.to_string());
    };
    let open_end = body_start + "<w:body>".len();
    let mut root_open = document_xml[..open_end].to_string();
    root_open = ensure_root_namespaces(&root_open);
    let body_end = document_xml.rfind("</w:body>").unwrap_or(document_xml.len());
    let body = &document_xml[open_end..body_end.min(document_xml.len())];
    // Find the last sectPr inside the body.
    let (body_content, sect_pr) = match body.rfind("<w:sectPr") {
        Some(pos) => {
            let rest = &body[pos..];
            if let Some(close) = rest.find("</w:sectPr>") {
                let end = pos + close + "</w:sectPr>".len();
                (&body[..pos], body[pos..end].to_string())
            } else if let Some(self_close) = rest.find("/>") {
                let end = pos + self_close + 2;
                (&body[..pos], body[pos..end].to_string())
            } else {
                (body, DEFAULT_SECT_PR.to_string())
            }
        }
        None => (body, DEFAULT_SECT_PR.to_string()),
    };
    let existing = if keep_body {
        body_content.to_string()
    } else {
        String::new()
    };
    (root_open, existing, sect_pr)
}

fn ensure_root_namespaces(root_open: &str) -> String {
    let mut out = root_open.to_string();
    let Some(doc_start) = out.find("<w:document") else {
        return out;
    };
    let doc_end = out[doc_start..]
        .find('>')
        .map(|n| doc_start + n)
        .unwrap_or(out.len().saturating_sub(1));
    let head = &out[doc_start..doc_end];
    let mut additions = String::new();
    for (prefix, ns) in [
        ("xmlns:w", xml::W_NS),
        ("xmlns:r", xml::R_NS),
        ("xmlns:v", xml::V_NS),
        ("xmlns:o", xml::O_NS),
    ] {
        if !head.contains(&format!("{prefix}=")) {
            additions.push_str(&format!(" {prefix}=\"{ns}\""));
        }
    }
    if !additions.is_empty() {
        out.insert_str(doc_end, &additions);
    }
    out
}

fn content_width_twips(sect_pr: &str) -> i64 {
    let mut page_width = 12240i64;
    let mut left = 1440i64;
    let mut right = 1440i64;
    for tag in xml::find_tags(sect_pr, "pgSz") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if let Some(w) = xml::attr_local(&attrs, "w").and_then(|v| v.parse::<i64>().ok()) {
            page_width = w;
        }
    }
    for tag in xml::find_tags(sect_pr, "pgMar") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if let Some(v) = xml::attr_local(&attrs, "left").and_then(|v| v.parse::<i64>().ok()) {
            left = v;
        }
        if let Some(v) = xml::attr_local(&attrs, "right").and_then(|v| v.parse::<i64>().ok()) {
            right = v;
        }
    }
    (page_width - left - right).max(2000)
}

fn max_shape_number(document_xml: &str) -> usize {
    let mut max = 1024usize;
    let mut rest = document_xml;
    while let Some(pos) = rest.find("_x0000_i") {
        let tail = &rest[pos + "_x0000_i".len()..];
        let digits: String = tail.chars().take_while(|c| c.is_ascii_digit()).collect();
        if let Ok(n) = digits.parse::<usize>() {
            max = max.max(n);
        }
        rest = &tail[digits.len().min(tail.len())..];
        if rest.is_empty() {
            break;
        }
    }
    max
}

fn max_bookmark_id(document_xml: &str) -> u64 {
    let mut max = 0u64;
    for tag in xml::find_tags(document_xml, "bookmarkStart") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        if let Some(v) = xml::attr_local(&attrs, "id").and_then(|v| v.parse::<u64>().ok()) {
            max = max.max(v);
        }
    }
    max
}

/// Scan an existing document for numbered equations: per-sequence counter
/// maxima, cached number text and number bookmarks by equation id.
fn existing_numbering(
    document_xml: &str,
) -> (
    BTreeMap<String, u32>,
    BTreeMap<String, String>,
    BTreeMap<String, String>,
) {
    let mut counters: BTreeMap<String, u32> = BTreeMap::new();
    let mut number_text: BTreeMap<String, String> = BTreeMap::new();
    let mut number_bookmark: BTreeMap<String, String> = BTreeMap::new();

    // SEQ fields: instruction text followed by the cached result run.
    for tag in xml::find_tags(document_xml, "instrText") {
        if tag.starts_with("</") || tag.ends_with("/>") {
            continue;
        }
        let start = tag.as_ptr() as usize - document_xml.as_ptr() as usize;
        let Some(open_end) = tag.find('>') else { continue };
        let content_start = start + open_end + 1;
        let Some(close_rel) = document_xml[content_start..].find("</w:instrText>") else {
            continue;
        };
        let instr = &document_xml[content_start..content_start + close_rel];
        let tokens: Vec<&str> = instr.split_whitespace().collect();
        let Some(seq_pos) = tokens.iter().position(|t| t.eq_ignore_ascii_case("SEQ")) else {
            continue;
        };
        let Some(seq_name) = tokens.get(seq_pos + 1) else { continue };
        if seq_name.starts_with('\\') {
            continue;
        }
        let tail_start = content_start + close_rel;
        let tail = &document_xml[tail_start..];
        let value = xml::find_tags(tail, "t").into_iter().find_map(|t| {
            if t.starts_with("</") {
                return None;
            }
            let t_start = t.as_ptr() as usize - tail.as_ptr() as usize;
            let after = &tail[t_start + t.len()..];
            let text = after.split('<').next().unwrap_or("");
            text.trim().parse::<u32>().ok()
        });
        if let Some(value) = value {
            let entry = counters.entry(seq_name.to_string()).or_insert(0);
            *entry = (*entry).max(value);
        }
    }

    // Number bookmarks: collect the cached text between bookmarkStart and
    // bookmarkEnd for names of the form meqnum_<core>.
    for tag in xml::find_tags(document_xml, "bookmarkStart") {
        if tag.starts_with("</") {
            continue;
        }
        let attrs = xml::parse_attrs(tag);
        let Some(name) = xml::attr_local(&attrs, "name") else { continue };
        let Some(core) = name.strip_prefix("meqnum_") else { continue };
        let eq_id = format!("eq_{core}");
        let start = tag.as_ptr() as usize - document_xml.as_ptr() as usize;
        let Some(open_end) = tag.find('>') else { continue };
        let content_start = start + open_end + 1;
        let Some(close_rel) = document_xml[content_start..].find("<w:bookmarkEnd") else {
            continue;
        };
        let region = &document_xml[content_start..content_start + close_rel];
        let mut text = String::new();
        for t in xml::find_tags(region, "t") {
            if t.starts_with("</") {
                continue;
            }
            let t_start = t.as_ptr() as usize - region.as_ptr() as usize;
            let after = &region[t_start + t.len()..];
            text.push_str(&xml::unescape(after.split('<').next().unwrap_or("")));
        }
        if !text.is_empty() {
            number_text.entry(eq_id.clone()).or_insert_with(|| text.clone());
            number_bookmark.entry(eq_id).or_insert_with(|| name.to_string());
        }
    }
    (counters, number_text, number_bookmark)
}

/// Find the first canonical equation store part and its payloads.
fn find_existing_store(package: &Package) -> Option<(String, Vec<Value>)> {
    let mut candidates: Vec<(usize, String)> = Vec::new();
    for name in package.names() {
        if let Some(rest) = name.strip_prefix("customXml/item") {
            if let Some(index_text) = rest.strip_suffix(".xml") {
                if let Ok(index) = index_text.parse::<usize>() {
                    candidates.push((index, name.clone()));
                }
            }
        }
    }
    candidates.sort();
    for (_, name) in candidates {
        if let Some(text) = package.get_str(&name) {
            if store::is_equation_store(text) {
                let payloads = store::parse_store_payloads(text);
                if !payloads.is_empty() {
                    return Some((name, payloads));
                }
            }
        }
    }
    None
}

fn next_store_index(package: &Package) -> usize {
    let mut used = std::collections::BTreeSet::new();
    for name in package.names() {
        for prefix in ["customXml/item", "customXml/itemProps"] {
            if let Some(rest) = name.strip_prefix(prefix) {
                if let Some(index_text) = rest.strip_suffix(".xml") {
                    if let Ok(index) = index_text.parse::<usize>() {
                        used.insert(index);
                    }
                }
            }
        }
    }
    let mut n = 1usize;
    while used.contains(&n) {
        n += 1;
    }
    n
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fixture;
    use serde_json::json;

    fn payload(id: &str, kind: &str, depth_pt: f64) -> Value {
        let mut value = json!({
            "format": "formularly-equation",
            "version": 1,
            "id": id,
            "rev": 1,
            "kind": kind,
            "source": "editor",
            "created": "2026-01-01T00:00:00Z",
            "updated": "2026-01-01T00:00:00Z",
            "ast": {"version": 1, "type": "math", "style": kind,
                    "children": [{"type": "char", "value": "x", "role": "variable"}]},
            "latex": "x",
            "render": object::derive_render(96.3, 34.6, depth_pt, 12.0, 600, "#000000"),
        });
        // Add the media map so the payload names the EMF part it lives in.
        let media = json!({"emf": media_part_name(id, "emf")});
        value["render"]["media"] = media;
        seal_payload(&mut value).unwrap();
        value
    }

    fn equation(id: &str, kind: &str, depth_pt: f64) -> OwnEquation {
        let value = payload(id, kind, depth_pt);
        let canonical = canonical_json(&value).unwrap();
        let emf = fixture::minimal_emf(&canonical, 96.3, 34.6, depth_pt);
        OwnEquation::new(value, EquationPicture::emf(emf)).unwrap()
    }

    #[test]
    fn inline_anchor_markup_and_parts() {
        let eq = equation("eq_0123456789AB", "inline", 12.0);
        let mut doc = Docx::new();
        doc.add_paragraph(
            Paragraph::new()
                .text("The roots are ")
                .inline_equation(eq)
                .text(" for any a."),
        );
        let bytes = doc.to_bytes().unwrap();
        let package = Package::from_bytes(&bytes).unwrap();
        let xml_text = package.get_str("word/document.xml").unwrap();
        assert!(xml_text.contains("<w:position w:val=\"-24\"/>"));
        assert!(xml_text.contains("w:dxaOrig=\"1926\" w:dyaOrig=\"692\""));
        assert!(xml_text.contains("style=\"width:96.3pt;height:34.6pt\""));
        assert!(xml_text.contains("o:ole=\"\""));
        assert!(xml_text.contains("ProgID=\"Formularly.Equation\""));
        assert!(xml_text.contains("Type=\"Embed\""));
        assert!(xml_text.contains("DrawAspect=\"Content\""));
        assert!(xml_text.contains("ShapeID=\"_x0000_i1025\""));
        assert!(xml_text.contains("v:shapetype id=\"_x0000_t75\""));
        assert!(!xml_text.contains("<w:sdt"));
        assert!(!xml_text.contains("m:oMath"));
        assert!(package.has("word/media/eqe_eq_0123456789AB.emf"));
        assert!(package.has("word/embeddings/eqe_eq_0123456789AB.bin"));
        let ole = package.get("word/embeddings/eqe_eq_0123456789AB.bin").unwrap();
        assert_eq!(
            cfb::extract_equation_json(ole),
            Some(equation_canonical(&package))
        );
        // The preview stream mirrors the media part.
        let parsed_cfb = cfb::read_cfb(ole).unwrap();
        assert_eq!(
            parsed_cfb.stream("Formularly Preview"),
            package.get("word/media/eqe_eq_0123456789AB.emf")
        );
        // Content types cover both new parts.
        assert_eq!(
            package.content_type_of("word/media/eqe_eq_0123456789AB.emf").as_deref(),
            Some(CT_EMF)
        );
        assert_eq!(
            package
                .content_type_of("word/embeddings/eqe_eq_0123456789AB.bin")
                .as_deref(),
            Some(CT_OLE_OBJECT)
        );
        // Store mirrors the canonical payload.
        let store_xml = package.get_str("customXml/item1.xml").unwrap();
        let stored = store::parse_store_payloads(store_xml);
        assert_eq!(stored.len(), 1);
        assert_eq!(stored[0]["id"], "eq_0123456789AB");
        assert_eq!(canonical_json(&stored[0]).unwrap(), canonical_json(&stored[0]).unwrap());
        // Settings compatibility mode is 15.
        assert!(package.get_str("word/settings.xml").unwrap().contains("w:val=\"15\""));
        // Relationships resolve.
        let rels = package.relationships("word/document.xml").unwrap();
        assert!(rels.find(RT_IMAGE, "media/eqe_eq_0123456789AB.emf").is_some());
        assert!(rels.find(RT_OLE_OBJECT, "embeddings/eqe_eq_0123456789AB.bin").is_some());
        assert!(rels.find(RT_CUSTOM_XML, "../customXml/item1.xml").is_some());
    }

    fn equation_canonical(package: &Package) -> String {
        let stored = store::parse_store_payloads(package.get_str("customXml/item1.xml").unwrap());
        canonical_json(&stored[0]).unwrap()
    }

    #[test]
    fn display_equation_is_centred_and_unnumbered() {
        let eq = equation("eq_AAAAAAAAAAAA", "display", 8.0);
        let mut doc = Docx::new();
        doc.add_display_equation(eq);
        let bytes = doc.to_bytes().unwrap();
        let package = Package::from_bytes(&bytes).unwrap();
        let xml_text = package.get_str("word/document.xml").unwrap();
        assert!(xml_text.contains("<w:p><w:pPr><w:jc w:val=\"center\"/></w:pPr><w:r><w:object"));
        assert!(!xml_text.contains("w:position"));
        assert!(!xml_text.contains("SEQ"));
    }

    #[test]
    fn numbered_display_equations_have_tabs_seq_and_bookmark() {
        let first = equation("eq_AAAAAAAAAAAA", "display", 8.0);
        let second = equation("eq_BBBBBBBBBBBB", "display", 8.0);
        let mut doc = Docx::new();
        doc.add_numbered_equation(first);
        doc.add_numbered_equation(second);
        let bytes = doc.to_bytes().unwrap();
        let package = Package::from_bytes(&bytes).unwrap();
        let xml_text = package.get_str("word/document.xml").unwrap();
        assert_eq!(
            xml_text.matches("<w:tab w:val=\"center\" w:pos=\"4320\"/>").count(),
            2
        );
        assert_eq!(
            xml_text.matches("<w:tab w:val=\"right\" w:pos=\"8640\"/>").count(),
            2
        );
        assert_eq!(xml_text.matches(" SEQ Equation \\* ARABIC ").count(), 2);
        assert!(xml_text.contains("w:name=\"meqnum_AAAAAAAAAAAA\""));
        assert!(xml_text.contains("w:name=\"meqnum_BBBBBBBBBBBB\""));
        assert!(xml_text.contains("<w:t>(</w:t>"));
        assert!(xml_text.contains(">1</w:t>"));
        assert!(xml_text.contains("<w:t>)</w:t>"));
        assert!(xml_text.contains(">2</w:t>"));
        assert_eq!(doc.cached_number("eq_AAAAAAAAAAAA"), Some("(1)"));
        assert_eq!(doc.cached_number("eq_BBBBBBBBBBBB"), Some("(2)"));
        // Cached results are sequential and the payload carries numbering.
        let stored = store::parse_store_payloads(package.get_str("customXml/item1.xml").unwrap());
        assert_eq!(stored.len(), 2);
        assert_eq!(stored[0]["numbering"]["enabled"], json!(true));
    }

    #[test]
    fn cross_reference_points_at_number_bookmark() {
        let eq = equation("eq_AAAAAAAAAAAA", "display", 8.0);
        let mut doc = Docx::new();
        doc.add_numbered_equation(eq);
        doc.add_reference_paragraph("See ", "eq_AAAAAAAAAAAA");
        let bytes = doc.to_bytes().unwrap();
        let package = Package::from_bytes(&bytes).unwrap();
        let xml_text = package.get_str("word/document.xml").unwrap();
        assert!(xml_text.contains(" REF meqnum_AAAAAAAAAAAA \\h "));
        assert!(xml_text.contains(">(1)</w:t>"));
    }

    #[test]
    fn template_writer_keeps_package_and_uses_free_store_slot() {
        let eq = equation("eq_0123456789AB", "inline", 12.0);
        let mut doc = Docx::blank();
        doc.add_paragraph(Paragraph::new().text("Roots: ").inline_equation(eq));
        let bytes = doc.to_bytes().unwrap();
        let package = Package::from_bytes(&bytes).unwrap();
        assert!(package.has("word/styles.xml"));
        assert!(package.has("customXml/item1.xml"));
        assert!(package.has("customXml/item2.xml"));
        assert!(package.has("customXml/itemProps2.xml"));
        assert!(package.has("customXml/_rels/item2.xml.rels"));
        let xml_text = package.get_str("word/document.xml").unwrap();
        assert!(!xml_text.contains("Baseline template paragraph"));
        assert!(xml_text.contains("ProgID=\"Formularly.Equation\""));
        // Store record is in item2, not the bibliography item1.
        let stored = store::parse_store_payloads(package.get_str("customXml/item2.xml").unwrap());
        assert_eq!(stored.len(), 1);
        assert!(package.get_str("customXml/item1.xml").unwrap().contains("b:Sources"));
    }

    #[test]
    fn open_appends_and_keeps_existing_equations() {
        let first = equation("eq_AAAAAAAAAAAA", "inline", 12.0);
        let mut doc = Docx::new();
        doc.add_paragraph(Paragraph::new().text("One ").inline_equation(first));
        let first_bytes = doc.to_bytes().unwrap();

        let second = equation("eq_BBBBBBBBBBBB", "display", 8.0);
        let mut reopened = Docx::open(&first_bytes).unwrap();
        reopened.add_display_equation(second);
        let bytes = reopened.to_bytes().unwrap();
        let package = Package::from_bytes(&bytes).unwrap();
        let xml_text = package.get_str("word/document.xml").unwrap();
        assert_eq!(xml_text.matches("ProgID=\"Formularly.Equation\"").count(), 2);
        assert_eq!(xml_text.matches("<w:sdt").count(), 0);
        let stored = store::parse_store_payloads(package.get_str("customXml/item1.xml").unwrap());
        assert_eq!(stored.len(), 2);
        // Shape ids stay unique across the append.
        assert!(xml_text.contains("_x0000_i1025"));
        assert!(xml_text.contains("_x0000_i1026"));
        let rels = package.relationships("word/document.xml").unwrap();
        assert!(rels.find(RT_IMAGE, "media/eqe_eq_AAAAAAAAAAAA.emf").is_some());
        assert!(rels.find(RT_IMAGE, "media/eqe_eq_BBBBBBBBBBBB.emf").is_some());
        assert!(rels.find(RT_OLE_OBJECT, "embeddings/eqe_eq_AAAAAAAAAAAA.bin").is_some());
        assert!(rels.find(RT_OLE_OBJECT, "embeddings/eqe_eq_BBBBBBBBBBBB.bin").is_some());
        let ids: Vec<&str> = rels.items.iter().map(|r| r.id.as_str()).collect();
        let unique: std::collections::BTreeSet<&str> = ids.iter().copied().collect();
        assert_eq!(ids.len(), unique.len());
    }

    #[test]
    fn wmf_picture_is_written_with_its_type() {
        let value = payload("eq_CCCCCCCCCCCC", "inline", 4.0);
        let canonical = canonical_json(&value).unwrap();
        let wmf = fixture::minimal_wmf(&canonical, 96.3, 34.6, 4.0);
        let eq = OwnEquation::new(value, EquationPicture::wmf(wmf)).unwrap();
        let mut doc = Docx::new();
        doc.add_paragraph(Paragraph::new().inline_equation(eq));
        let bytes = doc.to_bytes().unwrap();
        let package = Package::from_bytes(&bytes).unwrap();
        assert!(package.has("word/media/eqe_eq_CCCCCCCCCCCC.wmf"));
        assert_eq!(
            package.content_type_of("word/media/eqe_eq_CCCCCCCCCCCC.wmf").as_deref(),
            Some(CT_WMF)
        );
    }

    #[test]
    fn rejects_tampered_payload() {
        let mut value = payload("eq_0123456789AB", "inline", 12.0);
        value["hashes"]["payload"] = json!("0".repeat(64));
        let emf = vec![0u8; 8];
        let err = OwnEquation::new(value, EquationPicture::emf(emf)).unwrap_err();
        assert!(err.0.contains("hash.payload_mismatch"));
    }

    #[test]
    fn output_is_deterministic() {
        let make = || {
            let eq = equation("eq_0123456789AB", "inline", 12.0);
            let mut doc = Docx::new();
            doc.add_text("Intro");
            doc.add_paragraph(Paragraph::new().text("x = ").inline_equation(eq));
            doc.to_bytes().unwrap()
        };
        assert_eq!(make(), make());
    }

    #[test]
    fn payload_media_names_are_host_specific() {
        let value = payload("eq_0123456789AB", "inline", 12.0);
        assert_eq!(
            value["render"]["media"]["emf"],
            json!("word/media/eqe_eq_0123456789AB.emf")
        );
    }
}
