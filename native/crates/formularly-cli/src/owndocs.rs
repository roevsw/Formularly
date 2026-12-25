//! Own-equation document writers used by `export` and `examples`.
//!
//! Word and PowerPoint documents carry Formularly's own equations: an OLE
//! object of class `Formularly.Equation` beside a vector EMF picture, with the
//! lossless payload in the object and the customXml store.

use crate::args::{CliError, CliResult};
use crate::engine::{Engine, DEFAULT_DPI};
use crate::payload::{build_equation_with_identity_and_preferences, BuiltEquation, EquationIdentity, EquationRequest};
use formularly_ooxml::docx::{Docx, EquationPicture, OwnEquation, Paragraph};
use formularly_ooxml::pptx::{Picture as PptxPicture, PictureFormat as PptxFormat, PptxDeck, PptxEquation};
use formularly_picture::{render_picture, PictureOptions};
use serde_json::Value;

/// Picture format stored beside an own equation in exported documents.
///
/// Windows desktop Word and PowerPoint read the vector EMF (or WMF) metafile
/// best; Word for Mac and the browser hosts read the high-DPI PNG carrier,
/// which also carries the sealed payload in its `iTXt`/`tEXt` chunks.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ExportPictureFormat {
    Emf,
    Wmf,
    Png,
}

impl ExportPictureFormat {
    /// Parse a user-facing format name (`emf`, `wmf`, `png`; `auto` is
    /// resolved by the caller).
    pub fn parse(value: &str) -> Option<Self> {
        match value.trim().to_ascii_lowercase().as_str() {
            "emf" => Some(ExportPictureFormat::Emf),
            "wmf" => Some(ExportPictureFormat::Wmf),
            "png" => Some(ExportPictureFormat::Png),
            _ => None,
        }
    }

    /// Name written in reports and headers.
    pub fn as_str(self) -> &'static str {
        match self {
            ExportPictureFormat::Emf => "emf",
            ExportPictureFormat::Wmf => "wmf",
            ExportPictureFormat::Png => "png",
        }
    }

    fn docx_picture(self, pic: &formularly_picture::EnginePicture) -> EquationPicture {
        match self {
            ExportPictureFormat::Emf => EquationPicture::emf(pic.emf.clone()),
            ExportPictureFormat::Wmf => EquationPicture::wmf(pic.wmf.clone()),
            ExportPictureFormat::Png => EquationPicture::png(pic.png.clone()),
        }
    }

    fn pptx_picture(self, pic: &formularly_picture::EnginePicture) -> PptxPicture {
        match self {
            ExportPictureFormat::Emf => PptxPicture::new(PptxFormat::Emf, pic.emf.clone()),
            ExportPictureFormat::Wmf => PptxPicture::new(PptxFormat::Wmf, pic.wmf.clone()),
            ExportPictureFormat::Png => PptxPicture::new(PptxFormat::Png, pic.png.clone()),
        }
    }
}

impl Default for ExportPictureFormat {
    fn default() -> Self {
        ExportPictureFormat::Emf
    }
}

/// Minimum equation size used on slides so a default document export stays
/// readable when projected.
const SLIDE_MIN_FONT_PT: f64 = 28.0;
/// Largest equation frame on a 10 by 7.5 inch slide (points).
const SLIDE_EQUATION_MAX_WIDTH_PT: f64 = 9.0 * 72.0;
const SLIDE_EQUATION_MAX_HEIGHT_PT: f64 = 3.6 * 72.0;

fn built_preferences(built: &BuiltEquation) -> Option<&Value> {
    built
        .payload
        .get("extra")
        .and_then(|extra| extra.get("preferences"))
        .filter(|prefs| prefs.is_object())
}

fn picture(engine: &Engine, built: &BuiltEquation, font_pt: f64, dpi: u32, color: &str) -> CliResult<formularly_picture::EnginePicture> {
    let prefs = built_preferences(built);
    let options = PictureOptions {
        font_size_pt: font_pt,
        dpi: dpi as f64,
        color: color.to_string(),
        payload: Some(built.payload_json.clone()),
        sizes: prefs.and_then(|value| value.get("sizes")).filter(|value| value.is_object()).cloned(),
        spacing: prefs.and_then(|value| value.get("spacing")).filter(|value| value.is_object()).cloned(),
    };
    render_picture(engine.inner(), &built.ast, &options)
        .map_err(|error| CliError::failure(format!("picture: {error}")))
}

fn own_equation(
    engine: &Engine,
    built: &BuiltEquation,
    font_pt: f64,
    dpi: u32,
    color: &str,
    format: ExportPictureFormat,
) -> CliResult<OwnEquation> {
    let pic = picture(engine, built, font_pt, dpi, color)?;
    OwnEquation::from_json(&built.payload_json, format.docx_picture(&pic))
        .map_err(|error| CliError::failure(format!("equation object: {error}")))
}

fn as_cli<T>(result: Result<T, impl std::fmt::Display>) -> CliResult<T> {
    result.map_err(|error| CliError::failure(format!("document: {error}")))
}

/// Build a `.docx` whose equations are Formularly own OLE objects.
pub fn build_docx(
    engine: &Engine,
    title: &str,
    description: &str,
    equations: &[BuiltEquation],
    numbered: bool,
    font_pt: f64,
    dpi: u32,
    color: &str,
) -> CliResult<Vec<u8>> {
    build_docx_with_format(
        engine,
        title,
        description,
        equations,
        numbered,
        font_pt,
        dpi,
        color,
        ExportPictureFormat::Emf,
    )
}

/// Build a `.docx` using the requested picture carrier (EMF, WMF or PNG).
pub fn build_docx_with_format(
    engine: &Engine,
    title: &str,
    description: &str,
    equations: &[BuiltEquation],
    numbered: bool,
    font_pt: f64,
    dpi: u32,
    color: &str,
    picture_format: ExportPictureFormat,
) -> CliResult<Vec<u8>> {
    let mut doc = Docx::blank();
    if !title.is_empty() {
        doc.add_text(title);
    }
    if !description.is_empty() {
        doc.add_text(description);
    }
    for built in equations {
        let eq = own_equation(engine, built, font_pt, dpi, color, picture_format)?;
        if built.kind == "inline" {
            doc.add_paragraph(Paragraph::new().inline_equation(eq));
        } else if numbered || built.payload.get("numbering").map(|n| !n.is_null()).unwrap_or(false) {
            doc.add_numbered_equation(eq);
        } else {
            doc.add_display_equation(eq);
        }
    }
    as_cli(doc.to_bytes())
}

/// Build a `.pptx` whose equations are Formularly own OLE objects.
///
/// Equations are rendered at a readable slide size, scaled down only when a
/// single equation would not fit inside the slide margins, and flow onto new
/// slides instead of running past the bottom edge.
pub fn build_pptx(
    engine: &Engine,
    title: &str,
    description: &str,
    equations: &[BuiltEquation],
    numbered: bool,
    font_pt: f64,
    dpi: u32,
    color: &str,
) -> CliResult<Vec<u8>> {
    build_pptx_with_format(
        engine,
        title,
        description,
        equations,
        numbered,
        font_pt,
        dpi,
        color,
        ExportPictureFormat::Emf,
    )
}

/// Build a `.pptx` using the requested picture carrier (EMF, WMF or PNG).
pub fn build_pptx_with_format(
    engine: &Engine,
    title: &str,
    description: &str,
    equations: &[BuiltEquation],
    numbered: bool,
    font_pt: f64,
    dpi: u32,
    color: &str,
    picture_format: ExportPictureFormat,
) -> CliResult<Vec<u8>> {
    let mut deck = as_cli(PptxDeck::new())?;
    let mut slide = if deck.slide_count() > 0 {
        0
    } else {
        as_cli(deck.add_slide())?
    };
    if !title.is_empty() {
        let _ = deck.add_title(slide, title);
    }
    if !description.is_empty() {
        let _ = deck.add_body_text(slide, description, 14.0);
    }
    let target_font = if font_pt.is_finite() && font_pt > SLIDE_MIN_FONT_PT {
        font_pt
    } else {
        SLIDE_MIN_FONT_PT
    };
    for built in equations {
        let fitted = fit_equation_for_slide(engine, built, target_font, dpi, color)?;
        let pic = picture(engine, &fitted, target_font_for_metrics(&fitted), dpi, color)?;
        let mut eq = PptxEquation::new(
            fitted.id.clone(),
            fitted.latex.clone(),
            fitted.payload_json.clone(),
            picture_format.pptx_picture(&pic),
            pic.width_pt,
            pic.height_pt,
            pic.depth_pt,
        );
        if numbered || fitted.payload.get("numbering").map(|n| !n.is_null()).unwrap_or(false) {
            eq = eq.numbered();
        }
        let placed = as_cli(deck.add_equation_fitting(slide, eq))?;
        slide = placed.slide;
    }
    as_cli(deck.save())
}

fn target_font_for_metrics(built: &BuiltEquation) -> f64 {
    built
        .payload
        .get("style")
        .and_then(|style| style.get("size_pt"))
        .and_then(Value::as_f64)
        .unwrap_or(SLIDE_MIN_FONT_PT)
}

fn rebuild_at(
    engine: &Engine,
    built: &BuiltEquation,
    font_pt: f64,
    dpi: u32,
    color: &str,
) -> CliResult<BuiltEquation> {
    let metadata = built.payload.get("metadata");
    let numbering = built.payload.get("numbering");
    let request = EquationRequest {
        ast: Some(built.ast.clone()),
        latex: None,
        title: metadata
            .and_then(|m| m.get("title"))
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string(),
        description: metadata
            .and_then(|m| m.get("description"))
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string(),
        numbered: numbering.is_some(),
        inline: built.kind == "inline",
        source: built
            .payload
            .get("source")
            .and_then(Value::as_str)
            .unwrap_or("import")
            .to_string(),
    };
    let identity = EquationIdentity {
        id: Some(built.id.clone()),
        rev: Some(built.rev),
        created: built
            .payload
            .get("created")
            .and_then(Value::as_str)
            .map(str::to_string),
        updated: built
            .payload
            .get("updated")
            .and_then(Value::as_str)
            .map(str::to_string),
        source: built
            .payload
            .get("source")
            .and_then(Value::as_str)
            .map(str::to_string),
        number_value: numbering
            .and_then(|n| n.get("value"))
            .and_then(Value::as_i64),
    };
    build_equation_with_identity_and_preferences(
        engine,
        &request,
        font_pt,
        dpi,
        color,
        &identity,
        built_preferences(built),
    )
}

fn fit_equation_for_slide(
    engine: &Engine,
    built: &BuiltEquation,
    font_pt: f64,
    dpi: u32,
    color: &str,
) -> CliResult<BuiltEquation> {
    let first = rebuild_at(engine, built, font_pt, dpi, color)?;
    let scale_w = SLIDE_EQUATION_MAX_WIDTH_PT / first.metrics.width_pt.max(0.001);
    let scale_h = SLIDE_EQUATION_MAX_HEIGHT_PT / first.metrics.height_pt.max(0.001);
    let scale = scale_w.min(scale_h).min(1.0);
    if scale < 0.999 {
        rebuild_at(engine, &first, (font_pt * scale).max(4.0), dpi, color)
    } else {
        Ok(first)
    }
}

pub fn default_dpi() -> u32 {
    DEFAULT_DPI
}
