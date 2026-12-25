//! OpenDocument text (`.odt`) writer and reader for Formularly equations.
//!
//! Equations are stored the same way as in the Word and PowerPoint writers:
//! a Formularly vector picture (EMF or WMF produced by the picture pipeline,
//! PNG when a bitmap is supplied) whose comment record carries the lossless
//! canonical payload.  The package keeps a second copy of every payload in
//! `meta.xml` as an OpenDocument user-defined property named
//! `formularly.equation.<id>`, so tools can list and update equations without
//! decoding the picture.
//!
//! Placement rules:
//!
//! * inline equations are `draw:frame` elements anchored as characters
//!   (`text:anchor-type="as-char"`) inside their paragraph;
//! * display equations live in their own centred `Formula` paragraph;
//!   numbered ones use a `FormulaNumbered` paragraph with centre and right tab
//!   stops, a leading tab, the picture and the rendered number (for example
//!   `(1)`) after a second tab;
//! * pictures live in `Pictures/eqe_<core>.<ext>` and every part is listed in
//!   `META-INF/manifest.xml`;
//! * `mimetype` is the first zip entry and stored uncompressed, and the zip
//!   timestamps and part order are fixed so identical input gives identical
//!   bytes.

use std::collections::BTreeMap;
use std::io::{Cursor, Write};

use serde_json::Value;

use crate::docx::{OwnEquation, PictureFormat};
use crate::numbering::{self, NumberingConfig};
use crate::object::{
    self, alt_text_for, canonical_json, check_payload, id_core, is_numbered, ObjectError, GENERATOR,
};
use crate::opc::{self, Package};
use crate::xml;

/// Media type of an OpenDocument text package.
pub const ODT_MIMETYPE: &str = "application/vnd.oasis.opendocument.text";
/// OpenDocument version written into the package parts.
pub const ODF_VERSION: &str = "1.2";
/// Prefix of the `meta.xml` user-defined properties holding equation payloads.
pub const META_EQUATION_PREFIX: &str = "formularly.equation.";
/// Folder holding equation pictures inside the package.
pub const PICTURES_DIR: &str = "Pictures";
/// Content type of XML parts in the manifest.
pub const CT_TEXT_XML: &str = "text/xml";

const NS_OFFICE: &str = "urn:oasis:names:tc:opendocument:xmlns:office:1.0";
const NS_TEXT: &str = "urn:oasis:names:tc:opendocument:xmlns:text:1.0";
const NS_DRAW: &str = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0";
const NS_STYLE: &str = "urn:oasis:names:tc:opendocument:xmlns:style:1.0";
const NS_FO: &str = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0";
const NS_SVG: &str = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0";
const NS_XLINK: &str = "http://www.w3.org/1999/xlink";
const NS_META: &str = "urn:oasis:names:tc:opendocument:xmlns:meta:1.0";
const NS_DC: &str = "http://purl.org/dc/elements/1.1/";
const NS_MANIFEST: &str = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0";

const FRAME_STYLE: &str = "feqFrame";

/// Errors from building, reading or validating an OpenDocument package.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OdtError(pub String);

impl std::fmt::Display for OdtError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for OdtError {}

impl From<ObjectError> for OdtError {
    fn from(value: ObjectError) -> Self {
        OdtError(value.0)
    }
}
impl From<opc::OpcError> for OdtError {
    fn from(value: opc::OpcError) -> Self {
        OdtError(value.0)
    }
}

/// Part name of an equation picture inside an OpenDocument package.
pub fn picture_part_name(eq_id: &str, ext: &str) -> String {
    format!(
        "{PICTURES_DIR}/eqe_{}.{}",
        id_core(eq_id),
        ext.trim_start_matches('.').to_ascii_lowercase()
    )
}

/// Media type of a picture part for the OpenDocument manifest.
pub fn picture_media_type(format: PictureFormat) -> &'static str {
    match format {
        PictureFormat::Emf => "image/x-emf",
        PictureFormat::Wmf => "image/x-wmf",
        PictureFormat::Png => "image/png",
    }
}

/// Name of the `meta.xml` user-defined property holding an equation payload.
pub fn meta_property_name(eq_id: &str) -> String {
    format!("{META_EQUATION_PREFIX}{eq_id}")
}

/// One piece of a paragraph's content.
#[derive(Debug, Clone)]
pub enum OdtRun {
    Text(String),
    Tab,
    LineBreak,
    InlineEquation(OwnEquation),
}

/// A paragraph of text with optional inline equations.
#[derive(Debug, Clone, Default)]
pub struct OdtParagraph {
    pub runs: Vec<OdtRun>,
    /// Paragraph style name (`Title`, `Subtitle`, `Heading1`..`Heading3`,
    /// `Standard`, or a custom name).
    pub style: Option<String>,
    /// Horizontal alignment: `left`, `center`, `right` or `justify`.
    pub align: Option<String>,
}

impl OdtParagraph {
    pub fn new() -> Self {
        OdtParagraph::default()
    }
    pub fn text(mut self, text: &str) -> Self {
        self.runs.push(OdtRun::Text(text.to_string()));
        self
    }
    pub fn inline_equation(mut self, equation: OwnEquation) -> Self {
        self.runs.push(OdtRun::InlineEquation(equation));
        self
    }
    pub fn tab(mut self) -> Self {
        self.runs.push(OdtRun::Tab);
        self
    }
    pub fn line_break(mut self) -> Self {
        self.runs.push(OdtRun::LineBreak);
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

/// Numbering state resolved when a display equation is added.
#[derive(Debug, Clone)]
pub struct OdtNumberedDisplay {
    pub config: NumberingConfig,
    pub counter: u32,
    pub chapter: Option<String>,
}

/// A display equation with its optional number.
#[derive(Debug, Clone)]
pub struct OdtDisplayEquation {
    pub equation: OwnEquation,
    pub numbering: Option<OdtNumberedDisplay>,
}

/// A body block of an OpenDocument text.
#[derive(Debug, Clone)]
pub enum OdtBlock {
    Paragraph(OdtParagraph),
    DisplayEquation(OdtDisplayEquation),
}

/// A user-defined property from `meta.xml`.
#[derive(Debug, Clone, PartialEq, Eq)]
struct UserDefined {
    name: String,
    value_type: Option<String>,
    text: String,
}

#[derive(Debug, Clone, Default)]
struct ExistingMeta {
    title: Option<String>,
    description: Option<String>,
    user_defined: Vec<UserDefined>,
}

#[derive(Debug, Clone)]
struct ManifestEntry {
    full_path: String,
    media_type: String,
    version: Option<String>,
}

/// One equation picture found in an OpenDocument package.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OdtEquationRef {
    pub id: String,
    pub paragraph_index: usize,
    /// `inline` or `display`.
    pub anchor: String,
    pub picture_part: String,
    /// Picture extension without the dot (`emf`, `wmf` or `png`).
    pub format: String,
    /// Number rendered after the frame (for example `(2)`), when present.
    pub number_text: Option<String>,
}

/// Builder for an `.odt` package holding Formularly equations.
#[derive(Debug, Clone, Default)]
pub struct Odt {
    base_parts: BTreeMap<String, Vec<u8>>,
    base_order: Vec<String>,
    existing_content: String,
    existing_root_open: Option<String>,
    existing_auto_styles: String,
    existing_styles: Option<String>,
    existing_meta: ExistingMeta,
    existing_manifest: Vec<ManifestEntry>,
    auto_index_start: usize,
    blocks: Vec<OdtBlock>,
    counters: BTreeMap<String, u32>,
    number_text: BTreeMap<String, String>,
    title: Option<String>,
    description: Option<String>,
}

impl Odt {
    /// An empty document.
    pub fn new() -> Self {
        Odt::default()
    }

    /// Open an existing `.odt` and append new blocks to it.
    ///
    /// Existing body content, pictures, styles, metadata properties and
    /// manifest entries are preserved; new blocks are inserted before the
    /// closing `</office:text>`.
    pub fn open(bytes: &[u8]) -> Result<Self, OdtError> {
        let package = Package::from_bytes(bytes)?;
        let content = package
            .get_str("content.xml")
            .ok_or_else(|| OdtError("package has no content.xml".into()))?
            .to_string();
        let root_open = extract_open_tag(&content, "office:document-content")
            .ok_or_else(|| OdtError("content.xml has no office:document-content root".into()))?;
        let (existing_content, existing_auto_styles) = extract_text_body(&content)?;
        let mut counters = BTreeMap::new();
        let numbered = existing_content.matches("FormulaNumbered").count() as u32;
        if numbered > 0 {
            counters.insert(numbering::DEFAULT_SEQ_NAME.to_string(), numbered);
        }
        let existing_meta = match package.get_str("meta.xml") {
            Some(text) => parse_meta(text),
            None => ExistingMeta::default(),
        };
        let existing_manifest = match package.get_str("META-INF/manifest.xml") {
            Some(text) => parse_manifest(text),
            None => Vec::new(),
        };
        let existing_styles = package.get_str("styles.xml").map(|s| s.to_string());
        let auto_index_start = max_auto_style_index(&existing_auto_styles);
        let mut base_parts = BTreeMap::new();
        let mut base_order = Vec::new();
        for name in package.names() {
            if let Some(data) = package.get(name) {
                base_parts.insert(name.clone(), data.to_vec());
                base_order.push(name.clone());
            }
        }
        Ok(Odt {
            base_parts,
            base_order,
            existing_content,
            existing_root_open: Some(root_open),
            existing_auto_styles,
            existing_styles,
            existing_meta,
            existing_manifest,
            auto_index_start,
            blocks: Vec::new(),
            counters,
            number_text: BTreeMap::new(),
            title: None,
            description: None,
        })
    }

    /// Set the document title written to `meta.xml` and `dc:title`.
    pub fn set_title(&mut self, title: &str) -> &mut Self {
        self.title = Some(title.to_string());
        self
    }

    /// Set the document description written to `meta.xml`.
    pub fn set_description(&mut self, description: &str) -> &mut Self {
        self.description = Some(description.to_string());
        self
    }

    /// Append a prepared paragraph.
    pub fn add_paragraph(&mut self, paragraph: OdtParagraph) -> &mut Self {
        self.blocks.push(OdtBlock::Paragraph(paragraph));
        self
    }

    /// Append a paragraph holding plain text.
    pub fn add_text(&mut self, text: &str) -> &mut Self {
        self.add_paragraph(OdtParagraph::new().text(text))
    }

    /// Append a heading (`level` 1..3) with plain text.
    pub fn add_heading(&mut self, level: u8, text: &str) -> &mut Self {
        let level = level.clamp(1, 3);
        self.add_paragraph(OdtParagraph::new().text(text).style(&format!("Heading{level}")))
    }

    /// Append a display equation in its own centred paragraph.
    ///
    /// When the payload's `numbering` enables a number the equation is
    /// numbered; use [`Odt::add_numbered_equation`] to force numbering.
    pub fn add_display_equation(&mut self, equation: OwnEquation) -> &mut Self {
        if is_numbered(equation.payload()) {
            return self.add_numbered_equation(equation);
        }
        self.blocks.push(OdtBlock::DisplayEquation(OdtDisplayEquation {
            equation,
            numbering: None,
        }));
        self
    }

    /// Append a numbered display equation (`FormulaNumbered` paragraph with a
    /// centre tab, the picture, a right tab and the rendered number).
    pub fn add_numbered_equation(&mut self, equation: OwnEquation) -> &mut Self {
        let config = match NumberingConfig::from_payload(equation.payload()) {
            Some(cfg) => cfg,
            None => {
                let cfg = NumberingConfig::default();
                let value = serde_json::json!({
                    "enabled": true,
                    "seq_name": cfg.seq_name,
                    "template": cfg.template,
                });
                match equation.with_numbering(value) {
                    Ok(updated) => return self.push_numbered(updated, cfg),
                    Err(_) => return self.push_numbered(equation, cfg),
                }
            }
        };
        self.push_numbered(equation, config)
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
        self.blocks.push(OdtBlock::DisplayEquation(OdtDisplayEquation {
            equation,
            numbering: Some(OdtNumberedDisplay {
                config,
                counter,
                chapter: None,
            }),
        }));
        self
    }

    /// The rendered number text (`(1)`) for an equation numbered so far.
    pub fn cached_number(&self, eq_id: &str) -> Option<&str> {
        self.number_text.get(eq_id).map(|s| s.as_str())
    }

    /// Serialise the document to `.odt` bytes.
    pub fn to_bytes(&self) -> Result<Vec<u8>, OdtError> {
        let mut state = BuildState {
            auto_index: self.auto_index_start,
            include_frame_style: !self.existing_auto_styles.contains("style:name=\"feqFrame\""),
            ..BuildState::default()
        };

        // Body blocks.
        let mut body = String::new();
        let mut new_payloads: BTreeMap<String, Value> = BTreeMap::new();
        for block in &self.blocks {
            match block {
                OdtBlock::Paragraph(paragraph) => {
                    let style = state.paragraph_style(paragraph);
                    let mut runs = String::new();
                    for run in &paragraph.runs {
                        match run {
                            OdtRun::Text(text) => runs.push_str(&odf_text(text)),
                            OdtRun::Tab => runs.push_str("<text:tab/>"),
                            OdtRun::LineBreak => runs.push_str("<text:line-break/>"),
                            OdtRun::InlineEquation(eq) => {
                                runs.push_str(&state.render_equation(eq)?);
                                new_payloads.insert(eq.id().to_string(), eq.payload().clone());
                            }
                        }
                    }
                    match outline_level(paragraph.style.as_deref()) {
                        Some(level) => {
                            if runs.is_empty() {
                                body.push_str(&format!(
                                    "<text:h text:style-name=\"{}\" text:outline-level=\"{level}\"/>",
                                    xml::escape_attr(&style)
                                ));
                            } else {
                                body.push_str(&format!(
                                    "<text:h text:style-name=\"{}\" text:outline-level=\"{level}\">{runs}</text:h>",
                                    xml::escape_attr(&style)
                                ));
                            }
                        }
                        None => {
                            if runs.is_empty() {
                                body.push_str(&format!(
                                    "<text:p text:style-name=\"{}\"/>",
                                    xml::escape_attr(&style)
                                ));
                            } else {
                                body.push_str(&format!(
                                    "<text:p text:style-name=\"{}\">{runs}</text:p>",
                                    xml::escape_attr(&style)
                                ));
                            }
                        }
                    }
                }
                OdtBlock::DisplayEquation(display) => {
                    let frame = state.render_equation(&display.equation)?;
                    new_payloads.insert(display.equation.id().to_string(), display.equation.payload().clone());
                    match &display.numbering {
                        None => {
                            body.push_str(&format!(
                                "<text:p text:style-name=\"Formula\">{frame}</text:p>"
                            ));
                        }
                        Some(numbered) => {
                            let label = numbering::format_display(
                                &numbered.config.template,
                                numbered.counter,
                                numbered.chapter.as_deref(),
                            );
                            body.push_str(&format!(
                                "<text:p text:style-name=\"FormulaNumbered\"><text:tab/>{frame}<text:tab/>{}</text:p>",
                                xml::escape_text(&label)
                            ));
                        }
                    }
                }
            }
        }

        // Parts: base package without the parts regenerated below.
        let mut parts: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        let mut order: Vec<String> = Vec::new();
        for name in &self.base_order {
            if matches!(
                name.as_str(),
                "mimetype" | "content.xml" | "styles.xml" | "meta.xml" | "META-INF/manifest.xml"
            ) {
                continue;
            }
            if let Some(data) = self.base_parts.get(name) {
                parts.insert(name.clone(), data.clone());
                order.push(name.clone());
            }
        }
        for (name, data) in &state.pictures {
            if !parts.contains_key(name) {
                order.push(name.clone());
            }
            parts.insert(name.clone(), data.clone());
        }

        // content.xml
        let root_open = match &self.existing_root_open {
            Some(open) => ensure_content_namespaces(open),
            None => default_content_root(),
        };
        let auto_styles = format!(
            "{}{}",
            self.existing_auto_styles,
            state.auto_styles_xml()
        );
        let content_xml = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n{root_open}<office:automatic-styles>{auto_styles}</office:automatic-styles><office:body><office:text>{}{body}</office:text></office:body></office:document-content>",
            self.existing_content
        );
        parts.insert("content.xml".into(), content_xml.into_bytes());

        // styles.xml
        let styles_xml = match &self.existing_styles {
            Some(existing) => ensure_styles(existing),
            None => default_styles_xml(),
        };
        parts.insert("styles.xml".into(), styles_xml.into_bytes());

        // meta.xml
        let meta_xml = self.build_meta_xml(&new_payloads)?;
        parts.insert("meta.xml".into(), meta_xml.into_bytes());

        // META-INF/manifest.xml
        let manifest_xml = self.build_manifest_xml(&parts);
        parts.insert("META-INF/manifest.xml".into(), manifest_xml.into_bytes());

        // Package order: mimetype first, then the fixed documents, then base
        // parts in their original order and finally pictures by name.
        let mut ordered: Vec<(String, Vec<u8>)> = Vec::new();
        ordered.push(("mimetype".into(), ODT_MIMETYPE.as_bytes().to_vec()));
        for name in ["content.xml", "styles.xml", "meta.xml", "META-INF/manifest.xml"] {
            if let Some(data) = parts.get(name) {
                ordered.push((name.to_string(), data.clone()));
            }
        }
        // Keep other base parts in their original order, then sorted pictures.
        let base_rest: Vec<String> = order
            .iter()
            .filter(|n| !n.starts_with("Pictures/") && parts.contains_key(*n))
            .cloned()
            .collect();
        let mut pictures: Vec<String> = parts
            .keys()
            .filter(|n| n.starts_with("Pictures/"))
            .cloned()
            .collect();
        pictures.sort();
        for name in base_rest.into_iter().chain(pictures) {
            if let Some(data) = parts.get(&name) {
                ordered.push((name, data.clone()));
            }
        }

        write_odf_zip(&ordered)
    }

    /// Write the package to a file.
    pub fn write_to(&self, path: impl AsRef<std::path::Path>) -> Result<(), OdtError> {
        let bytes = self.to_bytes()?;
        std::fs::write(path.as_ref(), bytes).map_err(|e| OdtError(format!("cannot write file: {e}")))
    }

    fn build_meta_xml(&self, new_payloads: &BTreeMap<String, Value>) -> Result<String, OdtError> {
        let title = self.title.as_deref().or(self.existing_meta.title.as_deref());
        let description = self.description.as_deref().or(self.existing_meta.description.as_deref());
        // Existing user-defined properties, with matching equation entries
        // replaced by the newly rendered payloads.
        let mut entries: Vec<UserDefined> = Vec::new();
        for entry in &self.existing_meta.user_defined {
            if let Some(id) = id_from_meta_name(&entry.name) {
                if new_payloads.contains_key(&id) {
                    continue;
                }
            }
            entries.push(entry.clone());
        }
        for (id, payload) in new_payloads {
            let canonical = canonical_json(payload)?;
            entries.push(UserDefined {
                name: meta_property_name(id),
                value_type: Some("string".to_string()),
                text: canonical,
            });
        }
        entries.sort_by(|a, b| a.name.cmp(&b.name));
        let mut meta = String::new();
        meta.push_str(&format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<office:document-meta xmlns:office=\"{NS_OFFICE}\" xmlns:meta=\"{NS_META}\" xmlns:dc=\"{NS_DC}\" office:version=\"{ODF_VERSION}\"><office:meta>"
        ));
        meta.push_str(&format!("<meta:generator>{}</meta:generator>", xml::escape_text(GENERATOR)));
        if let Some(title) = title {
            meta.push_str(&format!("<dc:title>{}</dc:title>", xml::escape_text(title)));
        }
        if let Some(description) = description {
            meta.push_str(&format!("<dc:description>{}</dc:description>", xml::escape_text(description)));
        }
        for entry in &entries {
            let value_type = entry.value_type.as_deref().unwrap_or("string");
            meta.push_str(&format!(
                "<meta:user-defined meta:name=\"{}\" meta:value-type=\"{}\">{}</meta:user-defined>",
                xml::escape_attr(&entry.name),
                xml::escape_attr(value_type),
                xml::escape_text(&entry.text)
            ));
        }
        meta.push_str("</office:meta></office:document-meta>");
        Ok(meta)
    }

    fn build_manifest_xml(&self, parts: &BTreeMap<String, Vec<u8>>) -> String {
        let mut entries: BTreeMap<String, (String, Option<String>)> = BTreeMap::new();
        for entry in &self.existing_manifest {
            if entry.full_path == "/" {
                continue;
            }
            entries.insert(entry.full_path.clone(), (entry.media_type.clone(), entry.version.clone()));
        }
        for name in parts.keys() {
            if name == "META-INF/manifest.xml" {
                continue;
            }
            entries
                .entry(name.clone())
                .or_insert_with(|| (guess_media_type(name).to_string(), None));
        }
        // Drop manifest entries whose part is not in the package.
        entries.retain(|path, _| parts.contains_key(path));
        let mut out = String::new();
        out.push_str(&format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<manifest:manifest xmlns:manifest=\"{NS_MANIFEST}\" manifest:version=\"{ODF_VERSION}\">"
        ));
        out.push_str(&format!(
            "<manifest:file-entry manifest:full-path=\"/\" manifest:version=\"{ODF_VERSION}\" manifest:media-type=\"{ODT_MIMETYPE}\"/>"
        ));
        // Fixed document parts first, then the rest sorted by path.
        let fixed = ["content.xml", "styles.xml", "meta.xml"];
        for name in fixed {
            if let Some((media, version)) = entries.get(name) {
                out.push_str(&manifest_entry(name, media, version.as_deref()));
            }
        }
        for (path, (media, version)) in &entries {
            if fixed.contains(&path.as_str()) {
                continue;
            }
            out.push_str(&manifest_entry(path, media, version.as_deref()));
        }
        out.push_str("</manifest:manifest>");
        out
    }
}

/// Build an `.odt` package from title, description and display equations.
///
/// Equations whose payload carries an enabled `numbering` object are written
/// as numbered `FormulaNumbered` paragraphs; the others are centred.
pub fn build_odt(title: &str, description: &str, equations: &[OwnEquation]) -> Result<Vec<u8>, OdtError> {
    let mut doc = Odt::new();
    if !title.is_empty() {
        doc.set_title(title);
        doc.add_heading(1, title);
    }
    if !description.is_empty() {
        doc.set_description(description);
        doc.add_text(description);
    }
    for equation in equations {
        doc.add_display_equation(equation.clone());
    }
    doc.to_bytes()
}

#[derive(Default)]
struct BuildState {
    pictures: BTreeMap<String, Vec<u8>>,
    auto_styles: Vec<(String, String)>,
    auto_index: usize,
    include_frame_style: bool,
}

impl BuildState {
    fn render_equation(&mut self, eq: &OwnEquation) -> Result<String, OdtError> {
        check_payload(eq.payload())?;
        let id = eq.id().to_string();
        let ext = eq.picture().format.extension().to_string();
        let part = picture_part_name(&id, &ext);
        if !self.pictures.contains_key(&part) {
            // Guard against two equations sharing an id but carrying different
            // picture formats: keep the name unique per id and format.
            self.pictures.insert(part.clone(), eq.picture().bytes.clone());
        }
        let alt = alt_text_for(&id, eq.rev());
        let description = eq
            .payload()
            .get("latex")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string())
            .unwrap_or_else(|| alt.clone());
        Ok(format!(
            "<draw:frame draw:style-name=\"{FRAME_STYLE}\" draw:name=\"Formularly Equation {id}\" text:anchor-type=\"as-char\" svg:width=\"{w}pt\" svg:height=\"{h}pt\" draw:z-index=\"0\"><draw:image xlink:href=\"{part}\" xlink:type=\"simple\" xlink:show=\"embed\" xlink:actuate=\"onLoad\"/><svg:title>{title}</svg:title><svg:desc>{desc}</svg:desc></draw:frame>",
            id = xml::escape_attr(&id),
            w = xml::format_pt(eq.width_pt()),
            h = xml::format_pt(eq.height_pt()),
            part = xml::escape_attr(&part),
            title = xml::escape_text(&alt),
            desc = xml::escape_text(&description),
        ))
    }

    fn paragraph_style(&mut self, paragraph: &OdtParagraph) -> String {
        let base = odf_style_name(paragraph.style.as_deref().unwrap_or("Standard"));
        let align = paragraph
            .align
            .as_deref()
            .and_then(|a| match a.to_ascii_lowercase().as_str() {
                "left" | "start" => Some("start"),
                "center" | "centre" => Some("center"),
                "right" | "end" => Some("end"),
                "justify" => Some("justify"),
                _ => None,
            });
        let known = matches!(
            base.as_str(),
            "Standard" | "Title" | "Subtitle" | "Heading_20_1" | "Heading_20_2" | "Heading_20_3"
                | "Formula" | "FormulaNumbered"
        );
        if align.is_none() && known {
            return base;
        }
        let key = format!("{base}|{}", align.unwrap_or(""));
        if let Some((name, _)) = self.auto_styles.iter().find(|(_, k)| *k == key) {
            return name.clone();
        }
        self.auto_index += 1;
        let name = format!("feqP{}", self.auto_index);
        let mut xml_style = format!(
            "<style:style style:name=\"{name}\" style:family=\"paragraph\" style:parent-style-name=\"{}\">",
            xml::escape_attr(&base)
        );
        if let Some(align) = align {
            xml_style.push_str(&format!(
                "<style:paragraph-properties fo:text-align=\"{align}\"/>"
            ));
        }
        xml_style.push_str("</style:style>");
        self.auto_styles.push((xml_style, key));
        name
    }

    fn auto_styles_xml(&self) -> String {
        let mut out = String::new();
        if self.include_frame_style {
            out.push_str(&format!(
                "<style:style style:name=\"{FRAME_STYLE}\" style:family=\"graphic\"><style:graphic-properties style:run-through=\"foreground\" style:wrap=\"none\" style:vertical-pos=\"top\" style:vertical-rel=\"baseline\"/></style:style>"
            ));
        }
        for (style, _) in &self.auto_styles {
            out.push_str(style);
        }
        out
    }
}

fn manifest_entry(path: &str, media_type: &str, version: Option<&str>) -> String {
    let mut out = format!(
        "<manifest:file-entry manifest:full-path=\"{}\" manifest:media-type=\"{}\"",
        xml::escape_attr(path),
        xml::escape_attr(media_type)
    );
    if let Some(version) = version {
        out.push_str(&format!(" manifest:version=\"{}\"", xml::escape_attr(version)));
    }
    out.push_str("/>");
    out
}

fn guess_media_type(name: &str) -> &'static str {
    let lower = name.to_ascii_lowercase();
    if lower.ends_with(".xml") || lower.ends_with(".rdf") {
        CT_TEXT_XML
    } else if lower.ends_with(".png") {
        "image/png"
    } else if lower.ends_with(".emf") {
        "image/x-emf"
    } else if lower.ends_with(".wmf") {
        "image/x-wmf"
    } else if lower.ends_with(".svg") {
        "image/svg+xml"
    } else if lower.ends_with(".jpg") || lower.ends_with(".jpeg") {
        "image/jpeg"
    } else {
        "application/octet-stream"
    }
}

/// Outline level of a heading style (`Heading1`, `Heading 2`, ...).
fn outline_level(style: Option<&str>) -> Option<u8> {
    let name = style?.trim();
    let rest = name.strip_prefix("Heading")?.trim_start_matches([' ', '_']);
    if !rest.is_empty() && rest.chars().all(|c| c.is_ascii_digit()) {
        rest.parse::<u8>().ok().filter(|n| (1..=10).contains(n))
    } else {
        None
    }
}

/// Map a paragraph style name to the OpenDocument style name.
fn odf_style_name(name: &str) -> String {
    let name = name.trim();
    if name.is_empty() {
        return "Standard".to_string();
    }
    match name {
        "Standard" | "Title" | "Subtitle" | "Formula" | "FormulaNumbered" => return name.to_string(),
        _ => {}
    }
    if let Some(rest) = name.strip_prefix("Heading") {
        let rest = rest.trim_start_matches([' ', '_']);
        if !rest.is_empty() && rest.chars().all(|c| c.is_ascii_digit()) {
            return format!("Heading_20_{rest}");
        }
    }
    name.replace(' ', "_20_")
}

/// Escape text for an OpenDocument paragraph, encoding spaces, tabs and line
/// breaks with the `text:` elements OpenDocument uses for them.
fn odf_text(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 8);
    let mut chars = text.chars().peekable();
    while let Some(ch) = chars.next() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '\t' => out.push_str("<text:tab/>"),
            '\n' => out.push_str("<text:line-break/>"),
            ' ' => {
                let mut count = 1usize;
                while matches!(chars.peek(), Some(' ')) {
                    chars.next();
                    count += 1;
                }
                if count == 1 {
                    out.push_str("<text:s/>");
                } else {
                    out.push_str(&format!("<text:s text:c=\"{count}\"/>"));
                }
            }
            c if (c as u32) < 0x20 && c != '\r' => {}
            c => out.push(c),
        }
    }
    out
}

fn default_content_root() -> String {
    format!(
        "<office:document-content xmlns:office=\"{NS_OFFICE}\" xmlns:text=\"{NS_TEXT}\" xmlns:draw=\"{NS_DRAW}\" xmlns:style=\"{NS_STYLE}\" xmlns:fo=\"{NS_FO}\" xmlns:svg=\"{NS_SVG}\" xmlns:xlink=\"{NS_XLINK}\" office:version=\"{ODF_VERSION}\">"
    )
}

/// Ensure the namespaces used by generated content exist on a preserved root
/// tag (documents opened from other producers).
fn ensure_content_namespaces(root_open: &str) -> String {
    let needed = [
        ("xmlns:office", NS_OFFICE),
        ("xmlns:text", NS_TEXT),
        ("xmlns:draw", NS_DRAW),
        ("xmlns:style", NS_STYLE),
        ("xmlns:fo", NS_FO),
        ("xmlns:svg", NS_SVG),
        ("xmlns:xlink", NS_XLINK),
    ];
    let mut insert = String::new();
    for (prefix, uri) in needed {
        if !root_open.contains(&format!("{prefix}=")) {
            insert.push_str(&format!(" {prefix}=\"{uri}\""));
        }
    }
    if insert.is_empty() {
        return root_open.to_string();
    }
    if let Some(pos) = root_open.rfind('>') {
        format!("{}{insert}{}", &root_open[..pos], &root_open[pos..])
    } else {
        root_open.to_string()
    }
}

fn default_styles_xml() -> String {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<office:document-styles xmlns:office=\"{NS_OFFICE}\" xmlns:style=\"{NS_STYLE}\" xmlns:text=\"{NS_TEXT}\" xmlns:fo=\"{NS_FO}\" xmlns:svg=\"{NS_SVG}\" office:version=\"{ODF_VERSION}\"><office:font-face-decls/><office:styles>{}</office:styles><office:automatic-styles><style:page-layout style:name=\"pm1\"><style:page-layout-properties fo:page-width=\"21cm\" fo:page-height=\"29.7cm\" style:print-orientation=\"portrait\" fo:margin-top=\"2cm\" fo:margin-bottom=\"2cm\" fo:margin-left=\"2.5cm\" fo:margin-right=\"2.5cm\"/></style:page-layout></office:automatic-styles><office:master-styles><style:master-page style:name=\"Standard\" style:page-layout-name=\"pm1\"/></office:master-styles></office:document-styles>",
        standard_styles_xml()
    )
}

fn standard_styles_xml() -> String {
    let mut out = String::new();
    out.push_str("<style:default-style style:family=\"paragraph\"><style:paragraph-properties fo:line-height=\"115%\" fo:margin-top=\"0cm\" fo:margin-bottom=\"0.2cm\"/><style:text-properties fo:font-size=\"12pt\"/></style:default-style>");
    out.push_str("<style:style style:name=\"Standard\" style:family=\"paragraph\" style:class=\"text\"/>");
    out.push_str("<style:style style:name=\"Title\" style:family=\"paragraph\" style:class=\"chapter\"><style:paragraph-properties fo:text-align=\"center\"/><style:text-properties fo:font-size=\"20pt\" fo:font-weight=\"bold\"/></style:style>");
    out.push_str("<style:style style:name=\"Subtitle\" style:family=\"paragraph\" style:class=\"chapter\"><style:paragraph-properties fo:text-align=\"center\"/><style:text-properties fo:font-size=\"13pt\" fo:font-style=\"italic\"/></style:style>");
    for (level, size) in [(1u8, "16pt"), (2, "14pt"), (3, "12pt")] {
        out.push_str(&format!(
            "<style:style style:name=\"Heading_20_{level}\" style:family=\"paragraph\" style:next-style-name=\"Standard\" style:class=\"text\"><style:paragraph-properties fo:margin-top=\"0.35cm\" fo:margin-bottom=\"0.21cm\" fo:keep-with-next=\"always\"/><style:text-properties fo:font-size=\"{size}\" fo:font-weight=\"bold\"/></style:style>"
        ));
    }
    out.push_str("<style:style style:name=\"Formula\" style:family=\"paragraph\"><style:paragraph-properties fo:text-align=\"center\"/></style:style>");
    out.push_str("<style:style style:name=\"FormulaNumbered\" style:family=\"paragraph\"><style:paragraph-properties fo:text-align=\"start\"><style:tab-stops><style:tab-stop style:position=\"8cm\" style:type=\"center\"/><style:tab-stop style:position=\"16cm\" style:type=\"right\"/></style:tab-stops></style:paragraph-properties></style:style>");
    out
}

/// Add the formula and numbering styles to an opened document's styles part
/// when they are missing.
fn ensure_styles(existing: &str) -> String {
    let mut additions = String::new();
    if !existing.contains("style:name=\"Formula\"") {
        additions.push_str("<style:style style:name=\"Formula\" style:family=\"paragraph\"><style:paragraph-properties fo:text-align=\"center\"/></style:style>");
    }
    if !existing.contains("style:name=\"FormulaNumbered\"") {
        additions.push_str("<style:style style:name=\"FormulaNumbered\" style:family=\"paragraph\"><style:paragraph-properties fo:text-align=\"start\"><style:tab-stops><style:tab-stop style:position=\"8cm\" style:type=\"center\"/><style:tab-stop style:position=\"16cm\" style:type=\"right\"/></style:tab-stops></style:paragraph-properties></style:style>");
    }
    if additions.is_empty() {
        return existing.to_string();
    }
    if let Some(pos) = existing.find("</office:styles>") {
        return format!("{}{}{}", &existing[..pos], additions, &existing[pos..]);
    }
    existing.to_string()
}

fn extract_open_tag(content: &str, name: &str) -> Option<String> {
    let needle = format!("<{name}");
    let start = content.find(&needle)?;
    let end = content[start..].find('>')? + start;
    let tag = &content[start..=end];
    if tag.ends_with("/>") {
        None
    } else {
        Some(tag.to_string())
    }
}

/// Extract the inner XML of `office:text` and of `office:automatic-styles`.
fn extract_text_body(content: &str) -> Result<(String, String), OdtError> {
    let open = content
        .find("<office:text")
        .ok_or_else(|| OdtError("content.xml has no office:text".into()))?;
    let open_end = content[open..]
        .find('>')
        .map(|i| open + i + 1)
        .ok_or_else(|| OdtError("content.xml office:text tag is not closed".into()))?;
    let close = content
        .rfind("</office:text>")
        .ok_or_else(|| OdtError("content.xml has no </office:text>".into()))?;
    if close < open_end {
        return Err(OdtError("content.xml office:text is malformed".into()));
    }
    let body = content[open_end..close].to_string();
    let auto = match content.find("<office:automatic-styles") {
        Some(start) => {
            let tag_end = content[start..].find('>').map(|i| start + i + 1);
            match tag_end {
                Some(inner_start) if !content[start..inner_start].ends_with("/>") => {
                    match content[inner_start..].find("</office:automatic-styles>") {
                        Some(len) => content[inner_start..inner_start + len].to_string(),
                        None => String::new(),
                    }
                }
                _ => String::new(),
            }
        }
        None => String::new(),
    };
    Ok((body, auto))
}

fn parse_meta(text: &str) -> ExistingMeta {
    let mut meta = ExistingMeta::default();
    let Ok(doc) = roxmltree::Document::parse(text) else {
        return meta;
    };
    for node in doc.descendants().filter(|n| n.is_element()) {
        match node.tag_name().name() {
            "title" => {
                let value = text_content(node);
                if !value.is_empty() {
                    meta.title = Some(value);
                }
            }
            "description" => {
                let value = text_content(node);
                if !value.is_empty() {
                    meta.description = Some(value);
                }
            }
            "user-defined" => {
                let name = node
                    .attributes()
                    .find(|a| a.name() == "name")
                    .map(|a| a.value().to_string())
                    .unwrap_or_default();
                if name.is_empty() {
                    continue;
                }
                let value_type = node
                    .attributes()
                    .find(|a| a.name() == "value-type")
                    .map(|a| a.value().to_string());
                meta.user_defined.push(UserDefined {
                    name,
                    value_type,
                    text: text_content(node),
                });
            }
            _ => {}
        }
    }
    meta
}

fn parse_manifest(text: &str) -> Vec<ManifestEntry> {
    let mut entries = Vec::new();
    let Ok(doc) = roxmltree::Document::parse(text) else {
        return entries;
    };
    for node in doc.descendants().filter(|n| n.is_element() && n.tag_name().name() == "file-entry") {
        let attr = |name: &str| {
            node.attributes()
                .find(|a| a.name() == name)
                .map(|a| a.value().to_string())
        };
        if let Some(full_path) = attr("full-path") {
            entries.push(ManifestEntry {
                full_path,
                media_type: attr("media-type").unwrap_or_default(),
                version: attr("version"),
            });
        }
    }
    entries
}

fn text_content(node: roxmltree::Node) -> String {
    let mut out = String::new();
    for child in node.children() {
        if child.is_text() {
            if let Some(text) = child.text() {
                out.push_str(text);
            }
        }
    }
    out
}

/// The equation id encoded in a `meta.xml` property name, if it is one.
fn id_from_meta_name(name: &str) -> Option<String> {
    let lower = name.to_ascii_lowercase();
    let rest = lower.strip_prefix(META_EQUATION_PREFIX)?;
    let original_tail = &name[name.len() - rest.len()..];
    if original_tail.is_empty() {
        None
    } else {
        Some(original_tail.to_string())
    }
}

/// Extract the equation id from a shape name such as `Formularly Equation eq_...`.
fn id_from_frame_name(name: &str) -> Option<String> {
    let bytes = name.as_bytes();
    let mut i = 0usize;
    while i + 3 <= bytes.len() {
        if &name[i..i + 3] == "eq_" {
            let mut j = i + 3;
            while j < bytes.len() && (bytes[j] as char).is_ascii_alphanumeric() {
                j += 1;
            }
            if j - i == 15 {
                let candidate = &name[i..j];
                if object::is_valid_id(candidate) {
                    return Some(candidate.to_string());
                }
            }
        }
        i += 1;
    }
    None
}

/// Highest `feqP<n>` auto style number already present in a document.
fn max_auto_style_index(auto_styles: &str) -> usize {
    let mut max = 0usize;
    let mut rest = auto_styles;
    while let Some(pos) = rest.find("feqP") {
        let tail = &rest[pos + 4..];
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

fn write_odf_zip(entries: &[(String, Vec<u8>)]) -> Result<Vec<u8>, OdtError> {
    let mut cursor = Cursor::new(Vec::new());
    {
        let mut writer = zip::ZipWriter::new(&mut cursor);
        for (index, (name, data)) in entries.iter().enumerate() {
            let stored = index == 0 && name == "mimetype";
            let method = if stored {
                zip::CompressionMethod::Stored
            } else {
                zip::CompressionMethod::Deflated
            };
            let options = zip::write::SimpleFileOptions::default()
                .compression_method(method)
                .last_modified_time(zip::DateTime::default())
                .unix_permissions(0o644);
            writer
                .start_file(name.as_str(), options)
                .map_err(|e| OdtError(format!("cannot start {name}: {e}")))?;
            writer
                .write_all(data)
                .map_err(|e| OdtError(format!("cannot write {name}: {e}")))?;
        }
        writer
            .finish()
            .map_err(|e| OdtError(format!("cannot finish package: {e}")))?;
    }
    Ok(cursor.into_inner())
}

/// Read the equation payloads stored in `meta.xml`, keyed by equation id.
pub fn read_meta_payloads(bytes: &[u8]) -> Result<BTreeMap<String, Value>, OdtError> {
    let package = Package::from_bytes(bytes)?;
    let meta = package
        .get_str("meta.xml")
        .ok_or_else(|| OdtError("package has no meta.xml".into()))?;
    let parsed = parse_meta(meta);
    let mut out = BTreeMap::new();
    for entry in parsed.user_defined {
        let Some(suffix_id) = id_from_meta_name(&entry.name) else {
            continue;
        };
        if !suffix_id.starts_with("eq_") {
            continue;
        }
        let value: Value = serde_json::from_str(&entry.text)
            .map_err(|e| OdtError(format!("{}: payload is not valid JSON: {e}", entry.name)))?;
        let id = value
            .get("id")
            .and_then(|v| v.as_str())
            .unwrap_or(suffix_id.as_str())
            .to_string();
        out.insert(id, value);
    }
    Ok(out)
}

/// List the equation pictures in an OpenDocument package in document order.
pub fn find_equations(bytes: &[u8]) -> Result<Vec<OdtEquationRef>, OdtError> {
    let package = Package::from_bytes(bytes)?;
    let content = package
        .get_str("content.xml")
        .ok_or_else(|| OdtError("package has no content.xml".into()))?;
    let doc = roxmltree::Document::parse(content).map_err(|e| OdtError(format!("content.xml: {e}")))?;
    let body = doc
        .descendants()
        .find(|n| {
            n.is_element()
                && n.tag_name().name() == "text"
                && n.tag_name().namespace() == Some(NS_OFFICE)
        })
        .unwrap_or(doc.root_element());
    let mut refs = Vec::new();
    let mut paragraph_index = 0usize;
    for child in body.children().filter(|c| c.is_element()) {
        let local = child.tag_name().name();
        if local != "p" && local != "h" {
            continue;
        }
        let style_name = child
            .attributes()
            .find(|a| a.name() == "style-name")
            .map(|a| a.value().to_string())
            .unwrap_or_default();
        let mut text = String::new();
        let mut frames = Vec::new();
        collect_paragraph(child, &mut text, &mut frames);
        let trimmed_text = text.trim_matches([' ', '\t', '\n', '\r']).to_string();
        let paragraph_has_text = !trimmed_text.is_empty();
        let formula_paragraph =
            style_name == "Formula" || style_name == "FormulaNumbered" || style_name.starts_with("PFEq");
        for frame in frames {
            let name = frame
                .attributes()
                .find(|a| a.name() == "name")
                .map(|a| a.value().to_string())
                .unwrap_or_default();
            let Some(id) = id_from_frame_name(&name) else {
                continue;
            };
            let picture_part = frame
                .descendants()
                .find(|n| n.is_element() && n.tag_name().name() == "image")
                .and_then(|img| img.attributes().find(|a| a.name() == "href").map(|a| a.value().to_string()))
                .unwrap_or_default();
            let format = picture_part
                .rsplit_once('.')
                .map(|(_, ext)| ext.to_ascii_lowercase())
                .unwrap_or_default();
            let numbered = style_name.contains("FormulaNumbered");
            let number_text = if numbered && paragraph_has_text {
                Some(trimmed_text.clone())
            } else {
                None
            };
            let anchor = if formula_paragraph || !paragraph_has_text {
                "display"
            } else {
                "inline"
            };
            refs.push(OdtEquationRef {
                id,
                paragraph_index,
                anchor: anchor.to_string(),
                picture_part,
                format,
                number_text,
            });
        }
        paragraph_index += 1;
    }
    Ok(refs)
}

fn collect_paragraph<'a, 'input>(
    node: roxmltree::Node<'a, 'input>,
    text: &mut String,
    frames: &mut Vec<roxmltree::Node<'a, 'input>>,
) {
    for child in node.children() {
        if child.is_text() {
            if let Some(value) = child.text() {
                text.push_str(value);
            }
            continue;
        }
        if !child.is_element() {
            continue;
        }
        match child.tag_name().name() {
            "frame" => frames.push(child),
            "s" => {
                let count = child
                    .attributes()
                    .find(|a| a.name() == "c")
                    .and_then(|a| a.value().parse::<usize>().ok())
                    .unwrap_or(1);
                text.push_str(&" ".repeat(count));
            }
            "tab" => text.push('\t'),
            "line-break" => text.push('\n'),
            _ => collect_paragraph(child, text, frames),
        }
    }
}

/// Validate the structure of an OpenDocument package and return error
/// messages (an empty list means the package is consistent).
pub fn validate_odt(bytes: &[u8]) -> Result<Vec<String>, OdtError> {
    let mut errors: Vec<String> = Vec::new();
    // Raw zip checks: mimetype first and stored uncompressed.
    {
        let mut archive = zip::ZipArchive::new(Cursor::new(bytes))
            .map_err(|e| OdtError(format!("cannot open package: {e}")))?;
        if archive.is_empty() {
            errors.push("package is empty".into());
        } else {
            let first = archive
                .by_index(0)
                .map_err(|e| OdtError(format!("cannot read first entry: {e}")))?;
            if first.name() != "mimetype" {
                errors.push(format!("first entry is {:?}, expected mimetype", first.name()));
            }
            if first.compression() != zip::CompressionMethod::Stored {
                errors.push("mimetype is compressed; OpenDocument requires it stored".into());
            }
        }
    }
    let package = Package::from_bytes(bytes)?;
    let mimetype = package.get_str("mimetype").unwrap_or("");
    if mimetype != ODT_MIMETYPE {
        errors.push(format!("mimetype is {mimetype:?}, expected {ODT_MIMETYPE:?}"));
    }
    for required in ["content.xml", "styles.xml", "meta.xml", "META-INF/manifest.xml"] {
        if !package.has(required) {
            errors.push(format!("missing part {required}"));
        }
    }
    for name in package.names() {
        if name.ends_with(".xml") || name.ends_with(".rdf") {
            if let Some(text) = package.get_str(name) {
                if let Err(e) = roxmltree::Document::parse(text) {
                    errors.push(format!("{name} is not well-formed XML: {e}"));
                }
            } else {
                errors.push(format!("{name} is not UTF-8"));
            }
        }
    }
    // Manifest coverage.
    if let Some(manifest) = package.get_str("META-INF/manifest.xml") {
        let entries = parse_manifest(manifest);
        let mut listed: BTreeMap<String, String> = BTreeMap::new();
        let mut root_ok = false;
        for entry in &entries {
            if entry.full_path == "/" {
                root_ok = entry.media_type == ODT_MIMETYPE;
                continue;
            }
            listed.insert(entry.full_path.clone(), entry.media_type.clone());
            if !package.has(&entry.full_path) {
                errors.push(format!("manifest lists missing part {}", entry.full_path));
            }
        }
        if !root_ok {
            errors.push("manifest has no root entry with the OpenDocument text media type".into());
        }
        for name in package.names() {
            if name == "mimetype" || name == "META-INF/manifest.xml" {
                continue;
            }
            if !listed.contains_key(name) {
                errors.push(format!("part {name} is not listed in META-INF/manifest.xml"));
            }
        }
        for (path, media) in &listed {
            if path.ends_with(".emf") && media != "image/x-emf" {
                errors.push(format!("{path} has media type {media}"));
            }
            if path.ends_with(".wmf") && media != "image/x-wmf" {
                errors.push(format!("{path} has media type {media}"));
            }
        }
    }
    // Equation payloads.
    let mut payloads: BTreeMap<String, Value> = BTreeMap::new();
    if let Some(meta) = package.get_str("meta.xml") {
        for entry in parse_meta(meta).user_defined {
            let Some(suffix_id) = id_from_meta_name(&entry.name) else {
                continue;
            };
            if !suffix_id.starts_with("eq_") {
                continue;
            }
            match serde_json::from_str::<Value>(&entry.text) {
                Ok(payload) => {
                    if let Err(e) = check_payload(&payload) {
                        errors.push(format!("{}: {e}", entry.name));
                    }
                    let id = payload
                        .get("id")
                        .and_then(|v| v.as_str())
                        .unwrap_or("")
                        .to_string();
                    if id != suffix_id {
                        errors.push(format!(
                            "{}: payload id is {id:?}, expected {suffix_id:?}",
                            entry.name
                        ));
                    }
                    payloads.insert(suffix_id, payload);
                }
                Err(e) => errors.push(format!("{}: unreadable payload JSON: {e}", entry.name)),
            }
        }
    }
    if let Some(content) = package.get_str("content.xml") {
        if content.contains("<m:oMath") || content.contains("<m:oMathPara") {
            errors.push("content.xml contains native OMML in an own-equation package".into());
        }
        match find_equations(bytes) {
            Ok(refs) => {
                for eq in &refs {
                    if !package.has(&eq.picture_part) {
                        errors.push(format!(
                            "equation {} names missing picture {}",
                            eq.id, eq.picture_part
                        ));
                    }
                    if !payloads.contains_key(&eq.id) {
                        errors.push(format!("equation {} has no payload in meta.xml", eq.id));
                    }
                }
                for id in payloads.keys() {
                    if !refs.iter().any(|r| &r.id == id) {
                        errors.push(format!("payload {id} has no picture frame in content.xml"));
                    }
                }
            }
            Err(e) => errors.push(format!("cannot read content.xml: {e}")),
        }
    }
    errors.sort();
    errors.dedup();
    Ok(errors)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn odf_style_names() {
        assert_eq!(odf_style_name("Heading1"), "Heading_20_1");
        assert_eq!(odf_style_name("Heading 2"), "Heading_20_2");
        assert_eq!(odf_style_name("My Style"), "My_20_Style");
        assert_eq!(odf_style_name(""), "Standard");
    }

    #[test]
    fn text_encoding_keeps_spaces_tabs_and_breaks() {
        assert_eq!(odf_text("a b"), "a<text:s/>b");
        assert_eq!(odf_text("a  b"), "a<text:s text:c=\"2\"/>b");
        assert_eq!(odf_text("x<y & z"), "x&lt;y<text:s/>&amp;<text:s/>z");
        assert_eq!(odf_text("a\tb\nc"), "a<text:tab/>b<text:line-break/>c");
    }

    #[test]
    fn meta_names_and_ids() {
        let name = meta_property_name("eq_0123456789AB");
        assert_eq!(name, "formularly.equation.eq_0123456789AB");
        assert_eq!(id_from_meta_name(&name).as_deref(), Some("eq_0123456789AB"));
        assert_eq!(id_from_meta_name("dc:title"), None);
        assert_eq!(
            id_from_frame_name("Formularly Equation eq_0123456789AB"),
            Some("eq_0123456789AB".to_string())
        );
        assert_eq!(id_from_frame_name("other"), None);
    }

    #[test]
    fn picture_part_names() {
        assert_eq!(picture_part_name("eq_0123456789AB", "EMF"), "Pictures/eqe_0123456789AB.emf");
        assert_eq!(picture_media_type(PictureFormat::Wmf), "image/x-wmf");
    }
}
