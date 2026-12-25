//! PowerPoint (`.pptx`) writer for Formularly's own equation objects.
//!
//! Each equation is stored the way PowerPoint expects an embedded OLE
//! object: a floating `p:graphicFrame` whose `a:graphicData` holds an
//! `mc:AlternateContent` pair of `p:oleObj` elements (`progId`
//! `Formularly.Equation`) with a `p:pic` fallback showing the vector
//! picture.  The package carries the compound file in
//! `ppt/embeddings/oleObjectN.bin` and the picture in
//! `ppt/media/imageN.emf` (or `.wmf`).
//!
//! Display equations are centred horizontally on the slide.  Numbered
//! equations get a companion text box at the right margin holding the
//! rendered number, for example `(1)`.
//!
//! ```
//! use formularly_ooxml::pptx::{build_deck, Picture, PictureFormat, PptxEquation, SlideContent};
//!
//! let picture = Picture::new(PictureFormat::Emf, vec![/* metafile bytes */]);
//! let equation = PptxEquation::new(
//!     "eq_0123456789AB",
//!     "E=mc^2",
//!     r#"{"format":"formularly-equation","format_version":1,"id":"eq_0123456789AB","latex":"E=mc^2"}"#,
//!     picture,
//!     90.0,
//!     30.0,
//!     8.0,
//! )
//! .numbered();
//! let slides = vec![SlideContent {
//!     title: Some("Energy".to_string()),
//!     text: None,
//!     equations: vec![equation],
//! }];
//! let bytes = build_deck(&slides).expect("deck");
//! assert!(bytes.starts_with(b"PK"));
//! ```

mod convert;
mod embed;
mod package;

pub use convert::{
    ConvertedSlideEquation, LegacySlideEquation, SlideAnchorKind,
};

use std::fmt;

use formularly_core::PRODUCT_VERSION;
use package::{
    Package, CT_OLE_OBJECT, CT_SLIDE, CT_TAGS, RT_IMAGE, RT_OLE_OBJECT, RT_SLIDE, RT_SLIDE_LAYOUT,
    RT_TAGS,
};

pub use embed::{
    build_equation_ole, clsid_text, parse_equation_ole, read_cfb, CfbFile, CompObjInfo,
    EquationObject, CLSID_BYTES, CLSID_TEXT, EQUATION_STREAM, PREVIEW_STREAM, PROGID,
};

/// English Metric Units (EMU) in one typographic point.
pub const EMU_PER_POINT: i64 = 12_700;
/// English Metric Units in one inch.
pub const EMU_PER_INCH: i64 = 914_400;

pub const NS_A: &str = "http://schemas.openxmlformats.org/drawingml/2006/main";
pub const NS_P: &str = "http://schemas.openxmlformats.org/presentationml/2006/main";
pub const NS_R: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
pub const NS_MC: &str = "http://schemas.openxmlformats.org/markup-compatibility/2006";
pub const NS_V: &str = "urn:schemas-microsoft-com:vml";

/// URI naming embedded OLE objects inside `a:graphicData`.
pub const OLE_GRAPHIC_DATA_URI: &str =
    "http://schemas.openxmlformats.org/presentationml/2006/ole";

/// Default template for equation numbers: `(1)`, `(2)`, ...
pub const DEFAULT_NUMBER_TEMPLATE: &str = "({n})";

const DEFAULT_SLIDE_WIDTH_EMU: i64 = 9_144_000;
const DEFAULT_SLIDE_HEIGHT_EMU: i64 = 6_858_000;
const SLIDE_MARGIN_EMU: i64 = 457_200;
const DEFAULT_TOP_EMU: i64 = 1_600_200;
const ROW_GAP_EMU: i64 = 304_800;
const NUMBER_BOX_WIDTH_EMU: i64 = 914_400;
const TITLE_TOP_EMU: i64 = 320_040;
const TITLE_HEIGHT_EMU: i64 = 731_520;
const DEFAULT_NUMBER_FONT_PT: f64 = 18.0;

const BLANK_PPTX: &[u8] = include_bytes!("../../templates/blank.pptx");

/// Errors raised while reading or writing PowerPoint packages.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PptxError {
    Zip(String),
    Xml(String),
    Invalid(String),
    Io(String),
}

impl fmt::Display for PptxError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            PptxError::Zip(msg) => write!(f, "package archive error: {msg}"),
            PptxError::Xml(msg) => write!(f, "package XML error: {msg}"),
            PptxError::Invalid(msg) => write!(f, "invalid presentation: {msg}"),
            PptxError::Io(msg) => write!(f, "package I/O error: {msg}"),
        }
    }
}

impl std::error::Error for PptxError {}

impl From<std::io::Error> for PptxError {
    fn from(err: std::io::Error) -> Self {
        PptxError::Io(err.to_string())
    }
}

/// Result alias used across the PowerPoint writer.
pub type Result<T> = std::result::Result<T, PptxError>;

pub(crate) fn escape_text(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for ch in text.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            c if (c as u32) < 0x20 && c != '\t' && c != '\n' && c != '\r' => {}
            c => out.push(c),
        }
    }
    out
}

pub(crate) fn escape_attr(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for ch in text.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&apos;"),
            c if (c as u32) < 0x20 && c != '\t' && c != '\n' && c != '\r' => {}
            c => out.push(c),
        }
    }
    out
}

/// Convert points to EMU, rounding to the nearest unit.
pub fn pt_to_emu(points: f64) -> i64 {
    (points * EMU_PER_POINT as f64).round() as i64
}

/// Convert EMU to points.
pub fn emu_to_pt(emu: i64) -> f64 {
    emu as f64 / EMU_PER_POINT as f64
}

/// Picture format stored in `ppt/media`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PictureFormat {
    Emf,
    Wmf,
    Png,
    Svg,
}

impl PictureFormat {
    /// File extension without the dot.
    pub fn extension(self) -> &'static str {
        match self {
            PictureFormat::Emf => "emf",
            PictureFormat::Wmf => "wmf",
            PictureFormat::Png => "png",
            PictureFormat::Svg => "svg",
        }
    }

    /// Content type registered in `[Content_Types].xml`.
    pub fn content_type(self) -> &'static str {
        match self {
            PictureFormat::Emf => "image/x-emf",
            PictureFormat::Wmf => "image/x-wmf",
            PictureFormat::Png => "image/png",
            PictureFormat::Svg => "image/svg+xml",
        }
    }

    /// Whether the format is a Windows metafile.
    pub fn is_metafile(self) -> bool {
        matches!(self, PictureFormat::Emf | PictureFormat::Wmf)
    }
}

/// One picture: format tag and encoded bytes.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Picture {
    pub format: PictureFormat,
    pub data: Vec<u8>,
}

impl Picture {
    pub fn new(format: PictureFormat, data: impl Into<Vec<u8>>) -> Self {
        Picture {
            format,
            data: data.into(),
        }
    }
}

/// One equation to place on a slide.
#[derive(Debug, Clone)]
pub struct PptxEquation {
    /// Stable equation identifier, for example `eq_0123456789AB`.
    pub id: String,
    /// LaTeX source kept with the object for search and accessibility.
    pub latex: String,
    /// Canonical JSON payload stored in the equation object's own stream.
    pub payload_json: String,
    /// Vector picture shown and printed by PowerPoint.
    pub picture: Picture,
    /// Optional cached preview stored in the object's `Formularly Preview`
    /// stream.  Defaults to the picture bytes.
    pub preview: Option<Vec<u8>>,
    /// Rendered width in points.
    pub width_pt: f64,
    /// Rendered height in points.
    pub height_pt: f64,
    /// Distance from the bottom of the picture up to the text baseline, in points.
    pub baseline_pt: f64,
    /// Pre-built compound file bytes.  When absent the writer builds the
    /// object from `payload_json` and the picture.
    pub ole: Option<Vec<u8>>,
    /// Explicit left edge in EMU; display equations are centred when absent.
    pub x_emu: Option<i64>,
    /// Explicit top edge in EMU; equations flow down the slide when absent.
    pub y_emu: Option<i64>,
    /// Whether the equation carries an equation number.
    pub numbered: bool,
    /// Alternative text; defaults to the LaTeX source.
    pub alt_text: Option<String>,
}

impl PptxEquation {
    /// Create an equation from its measured geometry and picture.
    pub fn new(
        id: impl Into<String>,
        latex: impl Into<String>,
        payload_json: impl Into<String>,
        picture: Picture,
        width_pt: f64,
        height_pt: f64,
        baseline_pt: f64,
    ) -> Self {
        PptxEquation {
            id: id.into(),
            latex: latex.into(),
            payload_json: payload_json.into(),
            picture,
            preview: None,
            width_pt,
            height_pt,
            baseline_pt,
            ole: None,
            x_emu: None,
            y_emu: None,
            numbered: false,
            alt_text: None,
        }
    }

    /// Mark the equation as numbered.
    pub fn numbered(mut self) -> Self {
        self.numbered = true;
        self
    }

    /// Place the equation at an explicit position on the slide.
    pub fn at(mut self, x_emu: i64, y_emu: i64) -> Self {
        self.x_emu = Some(x_emu);
        self.y_emu = Some(y_emu);
        self
    }

    /// Place the equation at an explicit position given in points.
    pub fn at_pt(mut self, x_pt: f64, y_pt: f64) -> Self {
        self.x_emu = Some(pt_to_emu(x_pt));
        self.y_emu = Some(pt_to_emu(y_pt));
        self
    }

    /// Supply a pre-built compound file for the embedded object.
    pub fn with_ole(mut self, ole: Vec<u8>) -> Self {
        self.ole = Some(ole);
        self
    }

    /// Override the alternative text.
    pub fn with_alt_text(mut self, text: impl Into<String>) -> Self {
        self.alt_text = Some(text.into());
        self
    }

    /// Emu geometry of the equation: `(width, height)`.
    pub fn size_emu(&self) -> (i64, i64) {
        (pt_to_emu(self.width_pt), pt_to_emu(self.height_pt))
    }
}

/// Result of placing one equation on a slide.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlacedEquation {
    pub slide: usize,
    pub id: String,
    pub shape_id: u32,
    pub x_emu: i64,
    pub y_emu: i64,
    pub width_emu: i64,
    pub height_emu: i64,
    pub number_text: Option<String>,
    pub number_shape_id: Option<u32>,
    pub ole_part: String,
    pub media_part: String,
    pub ole_relationship: String,
    pub picture_relationship: String,
}

/// Reference to an equation that is already on a slide.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DeckEquation {
    pub slide: usize,
    pub id: String,
    pub shape_id: u32,
    pub x_emu: i64,
    pub y_emu: i64,
    pub width_emu: i64,
    pub height_emu: i64,
    pub ole_part: String,
    pub media_part: String,
    pub number_text: Option<String>,
}

/// Content of one generated slide.
#[derive(Debug, Clone, Default)]
pub struct SlideContent {
    pub title: Option<String>,
    pub text: Option<String>,
    pub equations: Vec<PptxEquation>,
}

struct SlideState {
    part: String,
    base_xml: String,
    shapes: String,
    next_shape_id: u32,
    next_y: i64,
}

/// Builder and editor for `.pptx` presentations carrying Formularly equations.
pub struct PptxDeck {
    package: Package,
    slides: Vec<SlideState>,
    slide_width: i64,
    slide_height: i64,
    numbering_template: String,
    next_number: usize,
    next_slide_serial: usize,
    next_slide_id: u32,
    layout_part: String,
    placed: Vec<PlacedEquation>,
}

impl PptxDeck {
    /// Start a new presentation from the built-in blank template.
    pub fn new() -> Result<PptxDeck> {
        PptxDeck::from_bytes(BLANK_PPTX)
    }

    /// Open an existing presentation and append to it.
    pub fn open(bytes: &[u8]) -> Result<PptxDeck> {
        PptxDeck::from_bytes(bytes)
    }

    fn from_bytes(bytes: &[u8]) -> Result<PptxDeck> {
        let package = Package::from_bytes(bytes)?;
        let presentation = package
            .get_text("ppt/presentation.xml")
            .ok_or_else(|| PptxError::Invalid("package has no presentation part".into()))?;
        let (slide_width, slide_height) = parse_slide_size(&presentation)
            .unwrap_or((DEFAULT_SLIDE_WIDTH_EMU, DEFAULT_SLIDE_HEIGHT_EMU));
        let rels = package.relationships("ppt/presentation.xml")?;
        let mut rel_targets = std::collections::BTreeMap::new();
        for rel in &rels {
            rel_targets.insert(
                rel.id.clone(),
                package::resolve_target("ppt/presentation.xml", &rel.target),
            );
        }
        let mut slide_parts: Vec<String> = Vec::new();
        let mut next_slide_id = 256u32;
        let doc = roxmltree::Document::parse(presentation.trim_start_matches('\u{feff}'))
            .map_err(|e| PptxError::Xml(e.to_string()))?;
        for node in doc.descendants() {
            if node.is_element() && node.tag_name().name() == "sldId" {
                if let Some(id) = node.attribute("id").and_then(|v| v.parse::<u32>().ok()) {
                    next_slide_id = next_slide_id.max(id + 1);
                }
                if let Some(rid) = node.attribute((NS_R, "id")) {
                    if let Some(part) = rel_targets.get(rid) {
                        if package.has(part) && !slide_parts.contains(part) {
                            slide_parts.push(part.clone());
                        }
                    }
                }
            }
        }
        let mut layout_part = "ppt/slideLayouts/slideLayout7.xml".to_string();
        if let Some(first) = slide_parts.first() {
            if let Ok(slide_rels) = package.relationships(first) {
                if let Some(rel) = slide_rels.iter().find(|r| r.rel_type == RT_SLIDE_LAYOUT) {
                    layout_part = package::resolve_target(first, &rel.target);
                }
            }
        }
        let mut next_slide_serial = 1usize;
        for name in package.names() {
            if let Some(rest) = name.strip_prefix("ppt/slides/slide") {
                if let Some(num) = rest.strip_suffix(".xml").and_then(|s| s.parse::<usize>().ok()) {
                    next_slide_serial = next_slide_serial.max(num + 1);
                }
            }
        }
        let mut slides = Vec::new();
        let mut existing_xml: Vec<String> = Vec::new();
        for part in &slide_parts {
            let base_xml = package
                .get_text(part)
                .ok_or_else(|| PptxError::Invalid(format!("missing slide part {part}")))?;
            let next_shape_id = max_shape_id(&base_xml) + 1;
            existing_xml.push(base_xml.clone());
            slides.push(SlideState {
                part: part.clone(),
                base_xml,
                shapes: String::new(),
                next_shape_id: next_shape_id.max(2),
                next_y: DEFAULT_TOP_EMU,
            });
        }
        let next_number = max_existing_equation_number(&existing_xml);
        let mut deck = PptxDeck {
            package,
            slides,
            slide_width,
            slide_height,
            numbering_template: DEFAULT_NUMBER_TEMPLATE.to_string(),
            next_number,
            next_slide_serial,
            next_slide_id,
            layout_part,
            placed: Vec::new(),
        };
        if deck.slides.is_empty() {
            deck.add_slide()?;
        }
        Ok(deck)
    }

    /// Slide width and height in EMU.
    pub fn slide_size_emu(&self) -> (i64, i64) {
        (self.slide_width, self.slide_height)
    }

    /// Number of slides in the deck.
    pub fn slide_count(&self) -> usize {
        self.slides.len()
    }

    /// Package part name of a slide.
    pub fn slide_part(&self, index: usize) -> Option<&str> {
        self.slides.get(index).map(|s| s.part.as_str())
    }

    /// Every equation placed so far, in placement order.
    pub fn placed_equations(&self) -> &[PlacedEquation] {
        &self.placed
    }

    /// Set the template used for equation numbers; must contain `{n}`.
    pub fn set_numbering_template(&mut self, template: &str) -> Result<()> {
        if !template.contains("{n}") {
            return Err(PptxError::Invalid(
                "equation number template must contain {n}".into(),
            ));
        }
        self.numbering_template = template.to_string();
        Ok(())
    }

    /// Current equation number template.
    pub fn numbering_template(&self) -> &str {
        &self.numbering_template
    }

    /// Append a blank slide and return its index.
    pub fn add_slide(&mut self) -> Result<usize> {
        let mut serial = self.next_slide_serial;
        let part = loop {
            let candidate = format!("ppt/slides/slide{serial}.xml");
            if !self.package.has(&candidate) {
                break candidate;
            }
            serial += 1;
        };
        self.next_slide_serial = serial + 1;

        let base_xml = new_slide_xml();
        self.package.set_text(&part, &base_xml);
        self.package.ensure_override_type(&part, CT_SLIDE)?;
        let rid = self
            .package
            .add_relationship("ppt/presentation.xml", RT_SLIDE, &part)?;
        let slide_id = self.next_slide_id.max(256);
        self.next_slide_id = slide_id + 1;
        let presentation = self
            .package
            .get_text("ppt/presentation.xml")
            .ok_or_else(|| PptxError::Invalid("package has no presentation part".into()))?;
        let updated = insert_slide_id(&presentation, slide_id, &rid)?;
        self.package.set_text("ppt/presentation.xml", &updated);
        let layout = self.layout_part.clone();
        self.package.add_relationship(&part, RT_SLIDE_LAYOUT, &layout)?;
        self.slides.push(SlideState {
            part,
            base_xml,
            shapes: String::new(),
            next_shape_id: 2,
            next_y: DEFAULT_TOP_EMU,
        });
        Ok(self.slides.len() - 1)
    }

    /// Add a title text box at the top of a slide.
    pub fn add_title(&mut self, slide: usize, text: &str) -> Result<u32> {
        let width = self.slide_width - 2 * SLIDE_MARGIN_EMU;
        let shape_id = self.next_shape_id(slide)?;
        let xml = text_box_xml(
            shape_id,
            "Title",
            None,
            SLIDE_MARGIN_EMU,
            TITLE_TOP_EMU,
            width.max(EMU_PER_INCH),
            TITLE_HEIGHT_EMU,
            text,
            32.0,
            true,
            "l",
            "t",
            "square",
        );
        self.push_shape(slide, &xml);
        let bottom = TITLE_TOP_EMU + TITLE_HEIGHT_EMU + ROW_GAP_EMU;
        if let Some(state) = self.slides.get_mut(slide) {
            state.next_y = state.next_y.max(bottom);
        }
        Ok(shape_id)
    }

    /// Add a plain text box with an explicit position in points.
    pub fn add_text(
        &mut self,
        slide: usize,
        x_pt: f64,
        y_pt: f64,
        width_pt: f64,
        height_pt: f64,
        text: &str,
        font_size_pt: f64,
    ) -> Result<u32> {
        let shape_id = self.next_shape_id(slide)?;
        let xml = text_box_xml(
            shape_id,
            "Text",
            None,
            pt_to_emu(x_pt),
            pt_to_emu(y_pt),
            pt_to_emu(width_pt).max(1),
            pt_to_emu(height_pt).max(1),
            text,
            font_size_pt,
            false,
            "l",
            "t",
            "square",
        );
        self.push_shape(slide, &xml);
        Ok(shape_id)
    }

    /// Add a body text box below the current content flow and return its id.
    pub fn add_body_text(&mut self, slide: usize, text: &str, font_size_pt: f64) -> Result<u32> {
        let lines = text.lines().count().max(1) as f64;
        let height_pt = (lines * font_size_pt * 1.4 + 8.0).max(font_size_pt * 1.6);
        let width = self.slide_width - 2 * SLIDE_MARGIN_EMU;
        let (x, y) = {
            let state = self
                .slides
                .get_mut(slide)
                .ok_or_else(|| PptxError::Invalid(format!("slide index {slide} is out of range")))?;
            let x = SLIDE_MARGIN_EMU;
            let y = state.next_y;
            state.next_y = y + pt_to_emu(height_pt) + ROW_GAP_EMU;
            (x, y)
        };
        let shape_id = self.next_shape_id(slide)?;
        let xml = text_box_xml(
            shape_id,
            "Text",
            None,
            x,
            y,
            width.max(EMU_PER_INCH),
            pt_to_emu(height_pt).max(1),
            text,
            font_size_pt,
            false,
            "l",
            "t",
            "square",
        );
        self.push_shape(slide, &xml);
        Ok(shape_id)
    }

    /// Place one equation on a slide.
    ///
    /// Display equations are centred horizontally unless an explicit `x_emu`
    /// is set; vertically they flow down the slide unless `y_emu` is set.
    /// The returned geometry records the final position and the package
    /// parts that were written.
    pub fn add_equation(&mut self, slide: usize, equation: PptxEquation) -> Result<PlacedEquation> {
        if slide >= self.slides.len() {
            return Err(PptxError::Invalid(format!(
                "slide index {slide} is out of range"
            )));
        }
        validate_equation(&equation)?;
        let (width_emu, height_emu) = equation.size_emu();
        let (width_emu, height_emu) = (width_emu.max(1), height_emu.max(1));

        let (x_emu, y_emu) = {
            let state = &mut self.slides[slide];
            let x = equation
                .x_emu
                .unwrap_or((self.slide_width - width_emu) / 2);
            let y = equation.y_emu.unwrap_or(state.next_y);
            if equation.y_emu.is_none() {
                state.next_y = y + height_emu + ROW_GAP_EMU;
            }
            (x, y)
        };

        // Embedded compound file.
        let ole_part = self
            .package
            .next_part_name("ppt/embeddings", "oleObject", "bin");
        let ole_bytes = equation_ole_bytes(&equation)?;
        self.package.set(&ole_part, ole_bytes);
        self.package.ensure_override_type(&ole_part, CT_OLE_OBJECT)?;

        // Vector picture part.
        let ext = equation.picture.format.extension();
        let media_part = self.package.next_part_name("ppt/media", "image", ext);
        self.package.set(&media_part, equation.picture.data.clone());
        self.package
            .ensure_media_type(&media_part, ext, equation.picture.format.content_type())?;

        let slide_part = self.slides[slide].part.clone();
        let ole_rid = self
            .package
            .add_relationship(&slide_part, RT_OLE_OBJECT, &ole_part)?;
        let picture_rid = self
            .package
            .add_relationship(&slide_part, RT_IMAGE, &media_part)?;
        let tags_part = self
            .package
            .next_part_name("ppt/tags", "tag", "xml");
        self.package
            .set_text(&tags_part, &equation_tags_xml(&equation)?);
        self.package
            .ensure_override_type(&tags_part, CT_TAGS)?;
        let tags_rid = self
            .package
            .add_relationship(&slide_part, RT_TAGS, &tags_part)?;

        let shape_id = self.next_shape_id(slide)?;
        let alt = equation
            .alt_text
            .clone()
            .unwrap_or_else(|| {
                if equation.latex.trim().is_empty() {
                    format!("Formularly Equation {}", equation.id)
                } else {
                    equation.latex.clone()
                }
            });
        let frame = equation_frame_xml(
            shape_id,
            &equation.id,
            &alt,
            x_emu,
            y_emu,
            width_emu,
            height_emu,
            &ole_rid,
            &picture_rid,
            Some(&tags_rid),
        );
        self.push_shape(slide, &frame);

        let mut number_text = None;
        let mut number_shape_id = None;
        if equation.numbered {
            self.next_number += 1;
            let display = self
                .numbering_template
                .replace("{n}", &self.next_number.to_string());
            let id = self.next_shape_id(slide)?;
            let number_x = self.slide_width - SLIDE_MARGIN_EMU - NUMBER_BOX_WIDTH_EMU;
            let companion = text_box_xml(
                id,
                &format!("Formularly Equation Number {}", equation.id),
                Some(&format!("Equation number {display}")),
                number_x,
                y_emu,
                NUMBER_BOX_WIDTH_EMU,
                height_emu,
                &display,
                DEFAULT_NUMBER_FONT_PT,
                false,
                "r",
                "ctr",
                "none",
            );
            self.push_shape(slide, &companion);
            number_text = Some(display);
            number_shape_id = Some(id);
        }

        let placed = PlacedEquation {
            slide,
            id: equation.id.clone(),
            shape_id,
            x_emu,
            y_emu,
            width_emu,
            height_emu,
            number_text,
            number_shape_id,
            ole_part,
            media_part,
            ole_relationship: ole_rid,
            picture_relationship: picture_rid,
        };
        self.placed.push(placed.clone());
        Ok(placed)
    }

    /// Place one equation on a slide, starting a new slide when the equation
    /// would otherwise run past the bottom margin.
    ///
    /// Explicitly positioned equations (`x_emu`/`y_emu`) are always placed on
    /// the given slide. The returned geometry names the slide actually used.
    pub fn add_equation_fitting(
        &mut self,
        slide: usize,
        equation: PptxEquation,
    ) -> Result<PlacedEquation> {
        if slide >= self.slides.len() {
            return Err(PptxError::Invalid(format!(
                "slide index {slide} is out of range"
            )));
        }
        let (_, height_emu) = equation.size_emu();
        let height_emu = height_emu.max(1);
        let bottom = self.slide_height - SLIDE_MARGIN_EMU;
        let overflow = equation.y_emu.is_none()
            && self.slides[slide].next_y.saturating_add(height_emu) > bottom
            && !self.slides[slide].shapes.is_empty();
        let target = if overflow {
            self.add_slide()?
        } else {
            slide
        };
        self.add_equation(target, equation)
    }

    /// Every own equation currently placed on the slides, in slide order.
    pub fn find_equations(&self) -> Result<Vec<DeckEquation>> {
        let mut out = Vec::new();
        for (index, slide) in self.slides.iter().enumerate() {
            let xml = insert_shapes(&slide.base_xml, &slide.shapes)?;
            let trimmed = xml.trim_start_matches('\u{feff}');
            let Ok(doc) = roxmltree::Document::parse(trimmed) else {
                continue;
            };
            let rels = self.package.relationships(&slide.part)?;
            for node in doc.descendants() {
                if !node.is_element() || node.tag_name().name() != "graphicFrame" {
                    continue;
                }
                let Some(geometry) = frame_geometry(node) else {
                    continue;
                };
                let resolve = |rid: &str| {
                    rels.iter()
                        .find(|rel| rel.id == rid)
                        .map(|rel| package::resolve_target(&slide.part, &rel.target))
                        .unwrap_or_default()
                };
                let number_text = find_companion(&doc, &geometry.id).map(|c| c.text);
                out.push(DeckEquation {
                    slide: index,
                    id: geometry.id,
                    shape_id: geometry.shape_id,
                    x_emu: geometry.x,
                    y_emu: geometry.y,
                    width_emu: geometry.cx,
                    height_emu: geometry.cy,
                    ole_part: resolve(&geometry.ole_rid),
                    media_part: resolve(&geometry.pic_rid),
                    number_text,
                });
            }
        }
        Ok(out)
    }

    /// Replace an equation that is already on a slide with new data and picture.
    ///
    /// The frame keeps its identifier and position; an equation that was
    /// centred stays centred for its new width, and an explicit position is
    /// kept unless the replacement carries one.  The equation number text is
    /// preserved (or added when the replacement becomes numbered).
    pub fn update_equation(
        &mut self,
        equation_id: &str,
        updated: PptxEquation,
    ) -> Result<DeckEquation> {
        validate_equation(&updated)?;
        if updated.id != equation_id {
            return Err(PptxError::Invalid(format!(
                "replacement id {} does not match {equation_id}",
                updated.id
            )));
        }
        let mut located = None;
        for (index, slide) in self.slides.iter().enumerate() {
            let xml = insert_shapes(&slide.base_xml, &slide.shapes)?;
            let trimmed = xml.trim_start_matches('\u{feff}').to_string();
            let Ok(doc) = roxmltree::Document::parse(&trimmed) else {
                continue;
            };
            for node in doc.descendants() {
                if !node.is_element() || node.tag_name().name() != "graphicFrame" {
                    continue;
                }
                let Some(geometry) = frame_geometry(node) else {
                    continue;
                };
                if geometry.id == equation_id {
                    let companion = find_companion(&doc, equation_id);
                    located = Some((index, trimmed.clone(), geometry, companion));
                    break;
                }
            }
            if located.is_some() {
                break;
            }
        }
        let (slide_index, xml, geometry, companion) = located.ok_or_else(|| {
            PptxError::Invalid(format!("equation {equation_id} is not on any slide"))
        })?;
        let slide_part = self.slides[slide_index].part.clone();
        let rels = self.package.relationships(&slide_part)?;
        let resolve = |rid: &str| -> Result<String> {
            rels.iter()
                .find(|rel| rel.id == rid)
                .map(|rel| package::resolve_target(&slide_part, &rel.target))
                .ok_or_else(|| PptxError::Invalid(format!("relationship {rid} not found")))
        };
        let ole_part = resolve(&geometry.ole_rid)?;
        let old_media_part = resolve(&geometry.pic_rid)?;

        let (new_cx, new_cy) = updated.size_emu();
        let (new_cx, new_cy) = (new_cx.max(1), new_cy.max(1));
        let was_centred = geometry.x == (self.slide_width - geometry.cx) / 2;
        let new_x = updated.x_emu.unwrap_or(if was_centred {
            (self.slide_width - new_cx) / 2
        } else {
            geometry.x
        });
        let new_y = updated.y_emu.unwrap_or(geometry.y);

        // Embedded object keeps its part name.
        let ole_bytes = equation_ole_bytes(&updated)?;
        self.package.set(&ole_part, ole_bytes);
        self.package.ensure_override_type(&ole_part, CT_OLE_OBJECT)?;

        // Picture part: replace in place for the same format, otherwise move
        // the slide relationship to a new media part.
        let new_ext = updated.picture.format.extension();
        let old_ext = old_media_part.rsplit('.').next().unwrap_or("");
        let media_part = if old_ext.eq_ignore_ascii_case(new_ext) {
            self.package
                .set(&old_media_part, updated.picture.data.clone());
            self.package.ensure_media_type(
                &old_media_part,
                new_ext,
                updated.picture.format.content_type(),
            )?;
            old_media_part.clone()
        } else {
            let part = self.package.next_part_name("ppt/media", "image", new_ext);
            self.package.set(&part, updated.picture.data.clone());
            self.package.ensure_media_type(
                &part,
                new_ext,
                updated.picture.format.content_type(),
            )?;
            self.package
                .set_relationship_target(&slide_part, &geometry.pic_rid, &part)?;
            if !self.package.is_part_referenced(&old_media_part)? {
                self.package.remove(&old_media_part);
                self.package.remove_override_type(&old_media_part)?;
            }
            part
        };

        let alt = updated
            .alt_text
            .clone()
            .unwrap_or_else(|| {
                if updated.latex.trim().is_empty() {
                    format!("Formularly Equation {}", updated.id)
                } else {
                    updated.latex.clone()
                }
            });
        let tags_part = match &geometry.tags_rid {
            Some(rid) => resolve(rid).ok(),
            None => None,
        };
        let (tags_part, tags_rid) = match tags_part {
            Some(part) if self.package.has(&part) => {
                (part, geometry.tags_rid.clone().unwrap_or_default())
            }
            _ => {
                let part = self
                    .package
                    .next_part_name("ppt/tags", "tag", "xml");
                let rid = if let Some(existing) = &geometry.tags_rid {
                    self.package
                        .set_relationship_target(&slide_part, existing, &part)?;
                    existing.clone()
                } else {
                    self.package
                        .add_relationship(&slide_part, RT_TAGS, &part)?
                };
                (part, rid)
            }
        };
        self.package
            .set_text(&tags_part, &equation_tags_xml(&updated)?);
        self.package
            .ensure_override_type(&tags_part, CT_TAGS)?;
        let new_frame = equation_frame_xml(
            geometry.shape_id,
            &updated.id,
            &alt,
            new_x,
            new_y,
            new_cx,
            new_cy,
            &geometry.ole_rid,
            &geometry.pic_rid,
            Some(&tags_rid),
        );
        let mut edits: Vec<(usize, usize, String)> = Vec::new();
        edits.push((geometry.range.start, geometry.range.end, new_frame));

        let mut number_text = None;
        let mut number_shape_id = None;
        if updated.numbered {
            if let Some(companion) = &companion {
                let display = companion.text.clone();
                let new_companion = text_box_xml(
                    companion.shape_id,
                    &format!("Formularly Equation Number {}", updated.id),
                    Some(&format!("Equation number {display}")),
                    self.slide_width - SLIDE_MARGIN_EMU - NUMBER_BOX_WIDTH_EMU,
                    new_y,
                    NUMBER_BOX_WIDTH_EMU,
                    new_cy,
                    &display,
                    DEFAULT_NUMBER_FONT_PT,
                    false,
                    "r",
                    "ctr",
                    "none",
                );
                edits.push((companion.range.start, companion.range.end, new_companion));
                number_text = Some(display);
                number_shape_id = Some(companion.shape_id);
            } else {
                self.next_number += 1;
                let display = self
                    .numbering_template
                    .replace("{n}", &self.next_number.to_string());
                let id = self.next_shape_id(slide_index)?;
                let new_companion = text_box_xml(
                    id,
                    &format!("Formularly Equation Number {}", updated.id),
                    Some(&format!("Equation number {display}")),
                    self.slide_width - SLIDE_MARGIN_EMU - NUMBER_BOX_WIDTH_EMU,
                    new_y,
                    NUMBER_BOX_WIDTH_EMU,
                    new_cy,
                    &display,
                    DEFAULT_NUMBER_FONT_PT,
                    false,
                    "r",
                    "ctr",
                    "none",
                );
                edits.push((geometry.range.end, geometry.range.end, new_companion));
                number_text = Some(display);
                number_shape_id = Some(id);
            }
        } else if let Some(companion) = &companion {
            edits.push((companion.range.start, companion.range.end, String::new()));
        }

        edits.sort_by(|a, b| b.0.cmp(&a.0).then(b.1.cmp(&a.1)));
        let mut new_xml = xml;
        for (start, end, replacement) in edits {
            new_xml.replace_range(start..end, &replacement);
        }
        self.slides[slide_index].base_xml = new_xml;
        self.slides[slide_index].shapes.clear();

        let result = DeckEquation {
            slide: slide_index,
            id: updated.id.clone(),
            shape_id: geometry.shape_id,
            x_emu: new_x,
            y_emu: new_y,
            width_emu: new_cx,
            height_emu: new_cy,
            ole_part: ole_part.clone(),
            media_part: media_part.clone(),
            number_text: number_text.clone(),
        };
        let placed = PlacedEquation {
            slide: slide_index,
            id: updated.id.clone(),
            shape_id: geometry.shape_id,
            x_emu: new_x,
            y_emu: new_y,
            width_emu: new_cx,
            height_emu: new_cy,
            number_text: number_text.clone(),
            number_shape_id,
            ole_part,
            media_part,
            ole_relationship: geometry.ole_rid.clone(),
            picture_relationship: geometry.pic_rid.clone(),
        };
        if let Some(existing) = self
            .placed
            .iter_mut()
            .find(|entry| entry.slide == slide_index && entry.id == updated.id)
        {
            *existing = placed;
        } else {
            self.placed.push(placed);
        }
        Ok(result)
    }

    fn next_shape_id(&mut self, slide: usize) -> Result<u32> {
        let state = self
            .slides
            .get_mut(slide)
            .ok_or_else(|| PptxError::Invalid(format!("slide index {slide} is out of range")))?;
        let id = state.next_shape_id.max(2);
        state.next_shape_id = id + 1;
        Ok(id)
    }

    fn push_shape(&mut self, slide: usize, xml: &str) {
        if let Some(state) = self.slides.get_mut(slide) {
            state.shapes.push_str(xml);
        }
    }

    /// Write the presentation to a file.
    pub fn write_to(&self, path: impl AsRef<std::path::Path>) -> Result<()> {
        std::fs::write(path, self.save()?)?;
        Ok(())
    }

    /// Serialise the presentation to `.pptx` bytes.
    pub fn save(&self) -> Result<Vec<u8>> {
        let mut package = self.package.clone();
        for slide in &self.slides {
            let xml = insert_shapes(&slide.base_xml, &slide.shapes)?;
            package.set_text(&slide.part, &xml);
        }
        if let Some(app) = package.get_text("docProps/app.xml") {
            let updated = replace_element_text(&app, "Slides", &self.slides.len().to_string());
            let updated = replace_element_text(
                &updated,
                "Application",
                &format!("Formularly {PRODUCT_VERSION}"),
            );
            package.set_text("docProps/app.xml", &updated);
        }
        package.to_bytes()
    }
}

/// Build a presentation from slide contents.
pub fn build_deck(slides: &[SlideContent]) -> Result<Vec<u8>> {
    let mut deck = PptxDeck::new()?;
    for (index, content) in slides.iter().enumerate() {
        let slide = if index == 0 { 0 } else { deck.add_slide()? };
        if let Some(title) = &content.title {
            deck.add_title(slide, title)?;
        }
        if let Some(text) = &content.text {
            deck.add_body_text(slide, text, 18.0)?;
        }
        for equation in &content.equations {
            deck.add_equation(slide, equation.clone())?;
        }
    }
    deck.save()
}

fn validate_equation(equation: &PptxEquation) -> Result<()> {
    if !equation.width_pt.is_finite()
        || !equation.height_pt.is_finite()
        || equation.width_pt <= 0.0
        || equation.height_pt <= 0.0
    {
        return Err(PptxError::Invalid(
            "equation width and height must be positive".into(),
        ));
    }
    if equation.id.trim().is_empty() {
        return Err(PptxError::Invalid("equation id is empty".into()));
    }
    if equation.payload_json.trim().is_empty() {
        return Err(PptxError::Invalid("equation payload is empty".into()));
    }
    Ok(())
}

fn equation_ole_bytes(equation: &PptxEquation) -> Result<Vec<u8>> {
    let bytes = match &equation.ole {
        Some(bytes) => bytes.clone(),
        None => {
            let preview = equation
                .preview
                .clone()
                .unwrap_or_else(|| equation.picture.data.clone());
            build_equation_ole(&equation.payload_json, Some(&preview))?
        }
    };
    if !bytes.starts_with(&embed::SIGNATURE) {
        return Err(PptxError::Invalid(
            "embedded equation object is not a compound file".into(),
        ));
    }
    Ok(bytes)
}

struct FrameGeometry {
    id: String,
    shape_id: u32,
    x: i64,
    y: i64,
    cx: i64,
    cy: i64,
    ole_rid: String,
    pic_rid: String,
    tags_rid: Option<String>,
    range: std::ops::Range<usize>,
}

struct CompanionLocation {
    shape_id: u32,
    text: String,
    range: std::ops::Range<usize>,
}

fn frame_geometry(node: roxmltree::Node<'_, '_>) -> Option<FrameGeometry> {
    let cnv = node
        .descendants()
        .find(|n| n.is_element() && n.tag_name().name() == "cNvPr")?;
    let name = cnv.attribute("name")?;
    let id = name.strip_prefix("Formularly Equation ")?.to_string();
    let shape_id = cnv.attribute("id")?.parse::<u32>().ok()?;
    let xfrm = node
        .children()
        .find(|n| n.is_element() && n.tag_name().name() == "xfrm")?;
    let off = xfrm
        .children()
        .find(|n| n.is_element() && n.tag_name().name() == "off")?;
    let ext = xfrm
        .children()
        .find(|n| n.is_element() && n.tag_name().name() == "ext")?;
    let x = off.attribute("x")?.parse::<i64>().ok()?;
    let y = off.attribute("y")?.parse::<i64>().ok()?;
    let cx = ext.attribute("cx")?.parse::<i64>().ok()?;
    let cy = ext.attribute("cy")?.parse::<i64>().ok()?;
    let ole = node
        .descendants()
        .find(|n| n.is_element() && n.tag_name().name() == "oleObj")?;
    let ole_rid = ole.attribute((NS_R, "id"))?.to_string();
    let blip = node
        .descendants()
        .find(|n| n.is_element() && n.tag_name().name() == "blip")?;
    let pic_rid = blip.attribute((NS_R, "embed"))?.to_string();
    let tags_rid = node
        .descendants()
        .find(|n| n.is_element() && n.tag_name().name() == "tags")
        .and_then(|n| n.attribute((NS_R, "id")))
        .map(|value| value.to_string());
    Some(FrameGeometry {
        id,
        shape_id,
        x,
        y,
        cx,
        cy,
        ole_rid,
        pic_rid,
        tags_rid,
        range: node.range(),
    })
}

fn find_companion(doc: &roxmltree::Document<'_>, equation_id: &str) -> Option<CompanionLocation> {
    let wanted = format!("Formularly Equation Number {equation_id}");
    for node in doc.descendants() {
        if !node.is_element() || node.tag_name().name() != "sp" {
            continue;
        }
        let Some(cnv) = node
            .descendants()
            .find(|n| n.is_element() && n.tag_name().name() == "cNvPr")
        else {
            continue;
        };
        if cnv.attribute("name") != Some(wanted.as_str()) {
            continue;
        }
        let shape_id = cnv.attribute("id")?.parse::<u32>().ok()?;
        let text: String = node
            .descendants()
            .filter(|n| n.is_element() && n.tag_name().name() == "t")
            .filter_map(|n| n.text())
            .collect();
        return Some(CompanionLocation {
            shape_id,
            text,
            range: node.range(),
        });
    }
    None
}

fn parse_slide_size(presentation: &str) -> Option<(i64, i64)> {
    let doc = roxmltree::Document::parse(presentation.trim_start_matches('\u{feff}')).ok()?;
    for node in doc.descendants() {
        if node.is_element() && node.tag_name().name() == "sldSz" {
            let cx = node.attribute("cx").and_then(|v| v.parse::<i64>().ok())?;
            let cy = node.attribute("cy").and_then(|v| v.parse::<i64>().ok())?;
            if cx > 0 && cy > 0 {
                return Some((cx, cy));
            }
        }
    }
    None
}

fn max_shape_id(xml: &str) -> u32 {
    let Ok(doc) = roxmltree::Document::parse(xml.trim_start_matches('\u{feff}')) else {
        return 1;
    };
    let mut max = 1u32;
    for node in doc.descendants() {
        if node.is_element() && node.tag_name().name() == "cNvPr" {
            if let Some(id) = node.attribute("id").and_then(|v| v.parse::<u32>().ok()) {
                max = max.max(id);
            }
        }
    }
    max
}

fn max_existing_equation_number(xml_parts: &[String]) -> usize {
    let mut max = 0usize;
    for xml in xml_parts {
        let Ok(doc) = roxmltree::Document::parse(xml.trim_start_matches('\u{feff}')) else {
            continue;
        };
        for node in doc.descendants() {
            if !node.is_element() || node.tag_name().name() != "cNvPr" {
                continue;
            }
            let name = node.attribute("name").unwrap_or("");
            if !name.starts_with("Formularly Equation Number ") {
                continue;
            }
            let Some(shape) = node.parent().and_then(|p| p.parent()) else {
                continue;
            };
            let mut text = String::new();
            for child in shape.descendants() {
                if child.is_element() && child.tag_name().name() == "t" {
                    if let Some(value) = child.text() {
                        text.push_str(value);
                    }
                }
            }
            let digits: String = text.chars().filter(|c| c.is_ascii_digit()).collect();
            if let Ok(value) = digits.parse::<usize>() {
                max = max.max(value);
            }
        }
    }
    max
}

fn new_slide_xml() -> String {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n\
<p:sld xmlns:a=\"{NS_A}\" xmlns:r=\"{NS_R}\" xmlns:p=\"{NS_P}\">\
<p:cSld><p:spTree>\
<p:nvGrpSpPr><p:cNvPr id=\"1\" name=\"\"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>\
<p:grpSpPr><a:xfrm><a:off x=\"0\" y=\"0\"/><a:ext cx=\"0\" cy=\"0\"/><a:chOff x=\"0\" y=\"0\"/><a:chExt cx=\"0\" cy=\"0\"/></a:xfrm></p:grpSpPr>\
</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
    )
}

fn insert_shapes(base_xml: &str, shapes: &str) -> Result<String> {
    if shapes.is_empty() {
        return Ok(base_xml.to_string());
    }
    if let Some(pos) = base_xml.rfind("</p:spTree>") {
        let mut out = String::with_capacity(base_xml.len() + shapes.len());
        out.push_str(&base_xml[..pos]);
        out.push_str(shapes);
        out.push_str(&base_xml[pos..]);
        return Ok(out);
    }
    if let Some(pos) = base_xml.find("<p:spTree/>") {
        let mut out = String::with_capacity(base_xml.len() + shapes.len());
        out.push_str(&base_xml[..pos]);
        out.push_str("<p:spTree>");
        out.push_str(shapes);
        out.push_str("</p:spTree>");
        out.push_str(&base_xml[pos + "<p:spTree/>".len()..]);
        return Ok(out);
    }
    Err(PptxError::Invalid(
        "slide has no shape tree".to_string(),
    ))
}

fn insert_slide_id(presentation: &str, slide_id: u32, rid: &str) -> Result<String> {
    let entry = format!("<p:sldId id=\"{slide_id}\" r:id=\"{}\"/>", escape_attr(rid));
    if let Some(pos) = presentation.find("</p:sldIdLst>") {
        let mut out = String::with_capacity(presentation.len() + entry.len());
        out.push_str(&presentation[..pos]);
        out.push_str(&entry);
        out.push_str(&presentation[pos..]);
        return Ok(out);
    }
    if let Some(pos) = presentation.find("<p:sldIdLst/>") {
        let mut out = String::with_capacity(presentation.len() + entry.len() + 24);
        out.push_str(&presentation[..pos]);
        out.push_str("<p:sldIdLst>");
        out.push_str(&entry);
        out.push_str("</p:sldIdLst>");
        out.push_str(&presentation[pos + "<p:sldIdLst/>".len()..]);
        return Ok(out);
    }
    if let Some(pos) = presentation.find("</p:presentation>") {
        let mut out = String::with_capacity(presentation.len() + entry.len() + 32);
        out.push_str(&presentation[..pos]);
        out.push_str("<p:sldIdLst>");
        out.push_str(&entry);
        out.push_str("</p:sldIdLst>");
        out.push_str(&presentation[pos..]);
        return Ok(out);
    }
    Err(PptxError::Invalid(
        "presentation has no slide list".to_string(),
    ))
}

fn replace_element_text(xml: &str, tag: &str, text: &str) -> String {
    let open = format!("<{tag}>");
    let close = format!("</{tag}>");
    if let (Some(start), Some(end)) = (xml.find(&open), xml.find(&close)) {
        if start + open.len() <= end {
            let mut out = String::with_capacity(xml.len() + text.len());
            out.push_str(&xml[..start + open.len()]);
            out.push_str(text);
            out.push_str(&xml[end..]);
            return out;
        }
    }
    xml.to_string()
}

#[allow(clippy::too_many_arguments)]
fn text_box_xml(
    shape_id: u32,
    name: &str,
    descr: Option<&str>,
    x: i64,
    y: i64,
    cx: i64,
    cy: i64,
    text: &str,
    font_size_pt: f64,
    bold: bool,
    align: &str,
    anchor: &str,
    wrap: &str,
) -> String {
    let size = (font_size_pt * 100.0).round().max(100.0) as i64;
    let descr_attr = match descr {
        Some(value) => format!(" descr=\"{}\"", escape_attr(value)),
        None => String::new(),
    };
    let mut paragraphs = String::new();
    let lines: Vec<&str> = if text.is_empty() {
        vec![""]
    } else {
        text.split('\n').collect()
    };
    for line in lines {
        let bold_attr = if bold { " b=\"1\"" } else { "" };
        paragraphs.push_str(&format!(
            "<a:p><a:pPr algn=\"{}\"/><a:r><a:rPr lang=\"en-US\" sz=\"{}\"{} dirty=\"0\"/><a:t xml:space=\"preserve\">{}</a:t></a:r></a:p>",
            escape_attr(align),
            size,
            bold_attr,
            escape_text(line)
        ));
    }
    format!(
        "<p:sp><p:nvSpPr><p:cNvPr id=\"{shape_id}\" name=\"{}\"{descr_attr}/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr>\
<p:spPr><a:xfrm><a:off x=\"{x}\" y=\"{y}\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>\
<p:txBody><a:bodyPr wrap=\"{}\" lIns=\"0\" tIns=\"0\" rIns=\"0\" bIns=\"0\" anchor=\"{}\"><a:noAutofit/></a:bodyPr><a:lstStyle/>{paragraphs}</p:txBody></p:sp>",
        escape_attr(name),
        escape_attr(wrap),
        escape_attr(anchor)
    )
}

/// Shape tags written next to every equation frame (FEQ_ID/FEQ_REV/FEQ_HASH/FEQ_KIND).
fn equation_tags_xml(equation: &PptxEquation) -> Result<String> {
    let payload: serde_json::Value = serde_json::from_str(&equation.payload_json)
        .map_err(|e| PptxError::Invalid(format!("equation payload is not JSON: {e}")))?;
    let id = payload
        .get("id")
        .and_then(|v| v.as_str())
        .unwrap_or(&equation.id);
    let rev = payload.get("rev").and_then(|v| v.as_u64()).unwrap_or(1);
    let kind = payload
        .get("kind")
        .and_then(|v| v.as_str())
        .unwrap_or(if payload.get("display").and_then(|v| v.as_bool()) == Some(false) {
            "inline"
        } else {
            "display"
        });
    let hash = payload
        .pointer("/hashes/payload")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let mut tags = format!(
        "<p:tag name=\"FEQ_ID\" val=\"{}\"/><p:tag name=\"FEQ_REV\" val=\"{}\"/>",
        escape_attr(id),
        rev
    );
    if !hash.is_empty() {
        tags.push_str(&format!(
            "<p:tag name=\"FEQ_HASH\" val=\"{}\"/>",
            escape_attr(hash)
        ));
    }
    tags.push_str(&format!(
        "<p:tag name=\"FEQ_KIND\" val=\"{}\"/>",
        escape_attr(kind)
    ));
    Ok(format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<p:tagLst xmlns:p=\"{NS_P}\">{tags}</p:tagLst>"
    ))
}

#[allow(clippy::too_many_arguments)]
fn equation_frame_xml(
    shape_id: u32,
    equation_id: &str,
    alt_text: &str,
    x: i64,
    y: i64,
    cx: i64,
    cy: i64,
    ole_rid: &str,
    picture_rid: &str,
    tags_rid: Option<&str>,
) -> String {
    let name = format!("Formularly Equation {equation_id}");
    let descr: String = alt_text.chars().take(255).collect();
    let ole_name = "Formularly Equation";
    let name_attr = escape_attr(&name);
    let descr_attr = escape_attr(&descr);
    let ole_rid_attr = escape_attr(ole_rid);
    let pic_rid_attr = escape_attr(picture_rid);
    let progid = escape_attr(PROGID);
    let nv_pr = match tags_rid {
        Some(rid) => format!(
            "<p:nvPr><p:custDataLst><p:tags r:id=\"{}\"/></p:custDataLst></p:nvPr>",
            escape_attr(rid)
        ),
        None => "<p:nvPr/>".to_string(),
    };
    format!(
        "<p:graphicFrame>\
<p:nvGraphicFramePr><p:cNvPr id=\"{shape_id}\" name=\"{name_attr}\" descr=\"{descr_attr}\"/><p:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect=\"1\"/></p:cNvGraphicFramePr>{nv_pr}</p:nvGraphicFramePr>\
<p:xfrm><a:off x=\"{x}\" y=\"{y}\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></p:xfrm>\
<a:graphic><a:graphicData uri=\"{OLE_GRAPHIC_DATA_URI}\">\
<mc:AlternateContent xmlns:mc=\"{NS_MC}\">\
<mc:Choice xmlns:v=\"{NS_V}\" Requires=\"v\">\
<p:oleObj name=\"{ole_name}\" r:id=\"{ole_rid_attr}\" imgW=\"{cx}\" imgH=\"{cy}\" progId=\"{progid}\"><p:embed/></p:oleObj>\
</mc:Choice>\
<mc:Fallback>\
<p:oleObj name=\"{ole_name}\" r:id=\"{ole_rid_attr}\" imgW=\"{cx}\" imgH=\"{cy}\" progId=\"{progid}\">\
<p:embed/>\
<p:pic><p:nvPicPr><p:cNvPr id=\"0\" name=\"\"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>\
<p:blipFill><a:blip r:embed=\"{pic_rid_attr}\"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>\
<p:spPr><a:xfrm><a:off x=\"{x}\" y=\"{y}\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></a:xfrm><a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr>\
</p:pic>\
</p:oleObj>\
</mc:Fallback>\
</mc:AlternateContent>\
</a:graphicData></a:graphic>\
</p:graphicFrame>"
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn escaping_covers_xml_special_characters() {
        assert_eq!(escape_text("a < b & c > d"), "a &lt; b &amp; c &gt; d");
        assert_eq!(
            escape_attr("x=\"1\" & 'y'"),
            "x=&quot;1&quot; &amp; &apos;y&apos;"
        );
    }

    #[test]
    fn points_and_emu_convert_both_ways() {
        assert_eq!(pt_to_emu(96.0), 1_219_200);
        assert_eq!(pt_to_emu(96.3), 1_223_010);
        assert!((emu_to_pt(1_219_200) - 96.0).abs() < 1e-9);
    }

    #[test]
    fn shape_tree_insertion_handles_both_forms() {
        let open = "<p:sld><p:spTree><p:nvGrpSpPr/></p:spTree></p:sld>";
        assert_eq!(
            insert_shapes(open, "<p:sp/>").unwrap(),
            "<p:sld><p:spTree><p:nvGrpSpPr/><p:sp/></p:spTree></p:sld>"
        );
        let empty = "<p:sld><p:spTree/></p:sld>";
        assert_eq!(
            insert_shapes(empty, "<p:sp/>").unwrap(),
            "<p:sld><p:spTree><p:sp/></p:spTree></p:sld>"
        );
    }

    #[test]
    fn slide_id_insertion_extends_the_list() {
        let pres = "<p:presentation><p:sldIdLst><p:sldId id=\"256\" r:id=\"rId7\"/></p:sldIdLst></p:presentation>";
        let updated = insert_slide_id(pres, 257, "rId8").unwrap();
        assert!(updated.contains("<p:sldId id=\"257\" r:id=\"rId8\"/>"));
        assert_eq!(updated.matches("<p:sldId ").count(), 2);
    }
}
