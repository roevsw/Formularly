//! OOXML package plumbing and anchor markup for Formularly equation objects.
//!
//! The helpers build the Word and PowerPoint anchor markup for an embedded
//! equation and the measurements it must agree with.  Package part and
//! relationship registration belongs to the document writers; the names and
//! helpers here are the ones they use.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::oleobject;

pub const CT_OLE_OBJECT: &str = "application/vnd.openxmlformats-officedocument.oleObject";
pub const RT_OLE_OBJECT: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject";
pub const RT_IMAGE: &str =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image";

pub const EMBEDDING_DIR_DOCX: &str = "word/embeddings";
pub const EMBEDDING_DIR_PPTX: &str = "ppt/embeddings";
pub const MEDIA_DIR_DOCX: &str = "word/media";
pub const MEDIA_DIR_PPTX: &str = "ppt/media";

pub const EMU_PER_POINT: i64 = 12700;
pub const TWIPS_PER_POINT: i64 = 20;

pub const OBJ_INFO_URI: &str = "http://schemas.openxmlformats.org/presentationml/2006/ole";

const NS_W: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const NS_V: &str = "urn:schemas-microsoft-com:vml";
const NS_O: &str = "urn:schemas-microsoft-com:office:office";
const NS_R: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const NS_P: &str = "http://schemas.openxmlformats.org/presentationml/2006/main";
const NS_A: &str = "http://schemas.openxmlformats.org/drawingml/2006/main";
const NS_MC: &str = "http://schemas.openxmlformats.org/markup-compatibility/2006";

pub const VML_SHAPETYPE: &str = concat!(
    "<v:shapetype id=\"_x0000_t75\" coordsize=\"21600,21600\" o:spt=\"75\" ",
    "o:preferrelative=\"t\" path=\"m@4@5l@4@11@9@11@9@5xe\" filled=\"f\" stroked=\"f\">",
    "<v:stroke joinstyle=\"miter\"/>",
    "<v:formulas>",
    "<v:f eqn=\"if lineDrawn pixelLineWidth 0\"/>",
    "<v:f eqn=\"sum @0 1 0\"/>",
    "<v:f eqn=\"sum 0 0 @1\"/>",
    "<v:f eqn=\"prod @2 1 2\"/>",
    "<v:f eqn=\"prod @3 21600 pixelWidth\"/>",
    "<v:f eqn=\"prod @3 21600 pixelHeight\"/>",
    "<v:f eqn=\"sum @0 0 1\"/>",
    "<v:f eqn=\"prod @6 1 2\"/>",
    "<v:f eqn=\"prod @7 21600 pixelWidth\"/>",
    "<v:f eqn=\"sum @8 21600 0\"/>",
    "<v:f eqn=\"prod @7 21600 pixelHeight\"/>",
    "<v:f eqn=\"sum @10 21600 0\"/>",
    "</v:formulas>",
    "<v:path o:extrusionok=\"f\" gradientshapeok=\"t\" o:connecttype=\"rect\"/>",
    "<o:lock v:ext=\"edit\" aspectratio=\"t\"/>",
    "</v:shapetype>"
);

pub fn image_content_type(ext: &str) -> Option<&'static str> {
    match ext.trim_start_matches('.').to_ascii_lowercase().as_str() {
        "png" => Some("image/png"),
        "svg" => Some("image/svg+xml"),
        "wmf" => Some("image/x-wmf"),
        "emf" => Some("image/x-emf"),
        "jpeg" | "jpg" => Some("image/jpeg"),
        "gif" => Some("image/gif"),
        "bmp" => Some("image/bmp"),
        "tif" | "tiff" => Some("image/tiff"),
        _ => None,
    }
}

// ---------------------------------------------------------------------------
// Measurements
// ---------------------------------------------------------------------------

fn py_round(value: f64) -> i64 {
    value.round_ties_even() as i64
}

pub fn pt_to_emu(points: f64) -> i64 {
    py_round(points * EMU_PER_POINT as f64)
}

pub fn pt_to_twips(points: f64) -> i64 {
    py_round(points * TWIPS_PER_POINT as f64)
}

/// `w:position` value that lowers an inline picture onto the text baseline.
///
/// The value is in half-points and negative for lowering, so a baseline
/// 12 pt above the bottom of the picture gives `-24`.
pub fn baseline_position_half_points(baseline_pt: f64) -> i64 {
    let half = if baseline_pt * 2.0 >= 0.0 {
        (baseline_pt * 2.0 + 0.5).floor() as i64
    } else {
        -((-baseline_pt * 2.0 + 0.5).floor() as i64)
    };
    -half
}

pub fn format_pt(value: f64) -> String {
    let text = format!("{:.3}", value);
    let trimmed = text.trim_end_matches('0').trim_end_matches('.');
    if trimmed.is_empty() || trimmed == "-0" {
        "0".to_string()
    } else {
        trimmed.to_string()
    }
}

// ---------------------------------------------------------------------------
// POSIX path helpers
// ---------------------------------------------------------------------------

pub fn posix_dirname(path: &str) -> String {
    match path.rfind('/') {
        Some(index) => {
            let dir = &path[..index];
            if index == 0 { "/".to_string() } else { dir.to_string() }
        }
        None => String::new(),
    }
}

pub fn relative_target(source_part: &str, target_part: &str) -> String {
    let base = if source_part.is_empty() { String::new() } else { posix_dirname(source_part) };
    if base.is_empty() || base == "/" {
        return target_part.to_string();
    }
    let base_parts: Vec<&str> = base.split('/').filter(|s| !s.is_empty()).collect();
    let target_parts: Vec<&str> = target_part.split('/').filter(|s| !s.is_empty()).collect();
    let mut common = 0usize;
    while common < base_parts.len() && common < target_parts.len()
        && base_parts[common] == target_parts[common]
    {
        common += 1;
    }
    let mut out: Vec<String> = Vec::new();
    for _ in common..base_parts.len() {
        out.push("..".to_string());
    }
    for part in &target_parts[common..] {
        out.push((*part).to_string());
    }
    if out.is_empty() {
        ".".to_string()
    } else {
        out.join("/")
    }
}

pub fn normalise_posix(path: &str) -> String {
    let mut parts: Vec<&str> = Vec::new();
    for part in path.split('/') {
        match part {
            "" | "." => {}
            ".." => {
                if !parts.is_empty() && *parts.last().unwrap() != ".." {
                    parts.pop();
                } else {
                    parts.push("..");
                }
            }
            other => parts.push(other),
        }
    }
    if parts.is_empty() {
        ".".to_string()
    } else {
        parts.join("/")
    }
}

pub fn resolve_target(source_part: &str, target: &str) -> String {
    if let Some(rest) = target.strip_prefix('/') {
        return rest.to_string();
    }
    let base = if source_part.is_empty() { String::new() } else { posix_dirname(source_part) };
    if base.is_empty() {
        normalise_posix(target)
    } else {
        normalise_posix(&format!("{base}/{target}"))
    }
}

pub fn rels_source_part(rels_name: &str) -> Option<String> {
    if rels_name == "_rels/.rels" {
        return Some(String::new());
    }
    let (directory, base) = match rels_name.rsplit_once('/') {
        Some((dir, base)) => (dir, base),
        None => ("", rels_name),
    };
    let dir_base = directory.rsplit('/').next().unwrap_or(directory);
    if dir_base != "_rels" || !base.ends_with(".rels") {
        return None;
    }
    let parent = posix_dirname(directory);
    let stem = &base[..base.len() - ".rels".len()];
    if parent.is_empty() {
        Some(stem.to_string())
    } else {
        Some(format!("{parent}/{stem}"))
    }
}

/// Stable `ObjectID` attribute value (`_` followed by a number).
pub fn object_id_for(eq_id: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(eq_id.as_bytes());
    let digest = hasher.finalize();
    let number = u32::from_be_bytes([digest[0], digest[1], digest[2], digest[3]]) as u64
        % 900_000_000 + 100_000_000;
    format!("_{number}")
}

fn xml_escape(text: &str) -> String {
    text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

// ---------------------------------------------------------------------------
// Embedded equation record
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EmbeddedEquation {
    pub host: String,
    pub index: usize,
    pub object_part: String,
    pub object_rid: String,
    pub preview_part: Option<String>,
    pub preview_rid: Option<String>,
    pub preview_ext: Option<String>,
    pub source_part: String,
}

impl EmbeddedEquation {
    pub fn as_json(&self) -> Value {
        json!({
            "host": self.host,
            "index": self.index,
            "object_part": self.object_part,
            "object_rid": self.object_rid,
            "preview_part": self.preview_part,
            "preview_rid": self.preview_rid,
            "preview_ext": self.preview_ext,
            "source_part": self.source_part,
        })
    }
}

// ---------------------------------------------------------------------------
// Word anchor markup
// ---------------------------------------------------------------------------

pub struct WordAnchorOptions<'a> {
    pub shape_id: Option<&'a str>,
    pub object_id: Option<&'a str>,
    pub title: &'a str,
    pub include_shapetype: bool,
}

impl Default for WordAnchorOptions<'_> {
    fn default() -> Self {
        WordAnchorOptions { shape_id: None, object_id: None, title: "", include_shapetype: true }
    }
}

/// Build the `w:object` run content for a Word document.
///
/// Place the returned element inside a `w:r`; for an inline equation add
/// `<w:rPr><w:position w:val="..."/></w:rPr>` using
/// [`baseline_position_half_points`].
pub fn word_ole_object_xml(embedding: &EmbeddedEquation, width_pt: f64, height_pt: f64,
                           options: &WordAnchorOptions<'_>) -> Result<String, String> {
    let Some(preview_rid) = &embedding.preview_rid else {
        return Err("a Word anchor needs a preview picture relationship".to_string());
    };
    let default_shape = format!("_x0000_i{}", 1024 + embedding.index);
    let shape_id = options.shape_id.unwrap_or(&default_shape);
    let default_object = object_id_for(&embedding.object_part);
    let object_id = options.object_id.unwrap_or(&default_object);
    let size_style = format!("width:{}pt;height:{}pt", format_pt(width_pt), format_pt(height_pt));
    let shapetype = if options.include_shapetype { VML_SHAPETYPE } else { "" };
    Ok(format!(
        "<w:object xmlns:w=\"{NS_W}\" xmlns:v=\"{NS_V}\" xmlns:o=\"{NS_O}\" xmlns:r=\"{NS_R}\" \
w:dxaOrig=\"{}\" w:dyaOrig=\"{}\">{}\
<v:shape id=\"{}\" type=\"#_x0000_t75\" style=\"{}\" o:ole=\"\">\
<v:imagedata r:id=\"{}\" o:title=\"{}\"/>\
</v:shape>\
<o:OLEObject Type=\"Embed\" ProgID=\"{}\" ShapeID=\"{}\" DrawAspect=\"Content\" \
ObjectID=\"{}\" r:id=\"{}\"/>\
</w:object>",
        pt_to_twips(width_pt), pt_to_twips(height_pt), shapetype,
        xml_escape(shape_id), size_style,
        xml_escape(preview_rid), xml_escape(options.title),
        oleobject::PROGID, xml_escape(shape_id),
        xml_escape(object_id), xml_escape(&embedding.object_rid),
    ))
}

/// Build a complete `w:r` holding an inline equation lowered onto the baseline.
pub fn word_inline_run_xml(embedding: &EmbeddedEquation, width_pt: f64, height_pt: f64,
                           baseline_pt: f64, options: &WordAnchorOptions<'_>)
                           -> Result<String, String> {
    let position = baseline_position_half_points(baseline_pt);
    let object_xml = word_ole_object_xml(embedding, width_pt, height_pt, options)?;
    Ok(format!(
        "<w:r xmlns:w=\"{NS_W}\"><w:rPr><w:position w:val=\"{position}\"/></w:rPr>{object_xml}</w:r>"))
}

// ---------------------------------------------------------------------------
// PowerPoint anchor markup
// ---------------------------------------------------------------------------

pub struct PptxFrameOptions<'a> {
    pub shape_id: i64,
    pub name: &'a str,
    pub img_w_emu: Option<i64>,
    pub img_h_emu: Option<i64>,
}

impl Default for PptxFrameOptions<'_> {
    fn default() -> Self {
        PptxFrameOptions { shape_id: 2, name: "Formularly Equation", img_w_emu: None, img_h_emu: None }
    }
}

/// Build a `p:graphicFrame` holding an embedded Formularly equation.
pub fn pptx_graphic_frame_xml(embedding: &EmbeddedEquation, x_emu: i64, y_emu: i64,
                              cx_emu: i64, cy_emu: i64, options: &PptxFrameOptions<'_>)
                              -> Result<String, String> {
    let Some(preview_rid) = &embedding.preview_rid else {
        return Err("a PowerPoint anchor needs a preview picture relationship".to_string());
    };
    let img_w = options.img_w_emu.unwrap_or(cx_emu);
    let img_h = options.img_h_emu.unwrap_or(cy_emu);
    let safe_name = xml_escape(options.name);
    let object_rid = xml_escape(&embedding.object_rid);
    let preview_rid = xml_escape(preview_rid);
    let progid = oleobject::PROGID;
    Ok(format!(
        "<p:graphicFrame xmlns:p=\"{NS_P}\" xmlns:a=\"{NS_A}\" xmlns:r=\"{NS_R}\" \
xmlns:mc=\"{NS_MC}\" xmlns:v=\"{NS_V}\">\
<p:nvGraphicFramePr>\
<p:cNvPr id=\"{}\" name=\"{}\"/>\
<p:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect=\"1\"/></p:cNvGraphicFramePr>\
<p:nvPr/>\
</p:nvGraphicFramePr>\
<p:xfrm><a:off x=\"{}\" y=\"{}\"/><a:ext cx=\"{}\" cy=\"{}\"/></p:xfrm>\
<a:graphic><a:graphicData uri=\"{OBJ_INFO_URI}\">\
<mc:AlternateContent>\
<mc:Choice Requires=\"v\">\
<p:oleObj name=\"{}\" r:id=\"{}\" imgW=\"{}\" imgH=\"{}\" progId=\"{}\"><p:embed/></p:oleObj>\
</mc:Choice>\
<mc:Fallback>\
<p:oleObj name=\"{}\" r:id=\"{}\" imgW=\"{}\" imgH=\"{}\" progId=\"{}\">\
<p:embed/>\
<p:pic>\
<p:nvPicPr><p:cNvPr id=\"0\" name=\"\"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>\
<p:blipFill><a:blip r:embed=\"{}\"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>\
<p:spPr><a:xfrm><a:off x=\"{}\" y=\"{}\"/><a:ext cx=\"{}\" cy=\"{}\"/></a:xfrm>\
<a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr>\
</p:pic>\
</p:oleObj>\
</mc:Fallback>\
</mc:AlternateContent>\
</a:graphicData></a:graphic>\
</p:graphicFrame>",
        options.shape_id, safe_name,
        x_emu, y_emu, cx_emu, cy_emu,
        safe_name, object_rid, img_w, img_h, progid,
        safe_name, object_rid, img_w, img_h, progid,
        preview_rid,
        x_emu, y_emu, cx_emu, cy_emu,
    ))
}
