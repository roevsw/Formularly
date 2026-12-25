//! In-place conversion of legacy slide equations to Formularly's own OLE
//! picture frames.
//!
//! Two legacy anchors are recognised:
//!
//! * Office Math equations living in a slide text box or graphic frame
//!   (`a14:m` / `m:oMathPara` / `m:oMath`), and
//! * picture anchors written by earlier releases (`p:pic` named
//!   `Formularly Equation eq_…` beside a `customXml` store record).
//!
//! Each anchor is replaced at the same slide position and size by a floating
//! `p:graphicFrame` holding `p:oleObj` (`Formularly.Equation`), a vector EMF
//! picture and the lossless payload, with the equation mirrored in the
//! `customXml` store.  Numbered equations receive a companion text box in the
//! same style as [`PptxDeck::add_equation`] (`(1)`, `(2)`, …), replacing any
//! stale number text on the anchor.

use std::collections::{BTreeMap, BTreeSet};

use roxmltree::Node;
use serde_json::Value;

use super::package::{
    resolve_target, Package, CT_CUSTOM_XML_PROPS, CT_OLE_OBJECT, CT_RELS, CT_TAGS, RT_CUSTOM_XML,
    RT_IMAGE, RT_OLE_OBJECT, RT_TAGS,
};
use super::{
    equation_frame_xml, equation_ole_bytes, equation_tags_xml, insert_shapes, text_box_xml,
    PptxDeck, PptxEquation, PptxError, Result, DEFAULT_NUMBER_FONT_PT, NUMBER_BOX_WIDTH_EMU,
    SLIDE_MARGIN_EMU,
};

const NS_M: &str = "http://schemas.openxmlformats.org/officeDocument/2006/math";
const NS_A14: &str = "http://schemas.microsoft.com/office/drawing/2010/main";
const NS_P: &str = "http://schemas.openxmlformats.org/presentationml/2006/main";
const NS_A: &str = "http://schemas.openxmlformats.org/drawingml/2006/main";
const NS_R: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const NS_MC: &str = "http://schemas.openxmlformats.org/markup-compatibility/2006";

const DEFAULT_X_EMU: i64 = 457_200;
const DEFAULT_Y_EMU: i64 = 1_600_200;
const DEFAULT_CX_EMU: i64 = 1_000_000;
const DEFAULT_CY_EMU: i64 = 500_000;

/// Which legacy anchor an entry on a slide came from.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SlideAnchorKind {
    /// Office Math (`a14:m` / `m:oMathPara` / `m:oMath`).
    Omml,
    /// A `p:pic` picture anchor written by an earlier release.
    Picture,
    /// An `Equation.DSMT4`-style OLE object on the slide.
    Mtef,
}

/// One legacy equation discovered on a slide.
#[derive(Debug, Clone)]
pub struct LegacySlideEquation {
    /// Zero-based slide index in presentation order.
    pub slide: usize,
    /// Package part name of the slide.
    pub part: String,
    /// One-based index among legacy equations on that slide.
    pub index: usize,
    /// Anchor mechanism that was found.
    pub anchor: SlideAnchorKind,
    /// Equation identifier recovered from the shape name, store record or
    /// file name, when one is present.
    pub equation_id: Option<String>,
    /// Whether the equation is a display equation.
    pub display: bool,
    /// Whether the equation carries an equation number.
    pub numbered: bool,
    /// Sequential equation number assigned to this equation during the pass.
    pub number: Option<usize>,
    /// Rendered number text, for example `(1)`.
    pub display_number: Option<String>,
    /// Shape identifier of the anchor.
    pub shape_id: u32,
    /// Shape name of the anchor.
    pub shape_name: String,
    /// Anchor left edge in EMU.
    pub x_emu: i64,
    /// Anchor top edge in EMU.
    pub y_emu: i64,
    /// Anchor width in EMU (zero when the anchor had no geometry).
    pub width_emu: i64,
    /// Anchor height in EMU (zero when the anchor had no geometry).
    pub height_emu: i64,
    /// Whether the replacement keeps the anchor geometry exactly.  Picture
    /// anchors and dedicated equation boxes do; generic text boxes keep their
    /// position but fit the rendered equation.
    pub preserve_size: bool,
    /// Point size recovered from the legacy OMML runs, when stated.
    pub font_pt: Option<f64>,
    /// OMML XML for an Office Math anchor (`m:oMathPara` or `m:oMath`).
    pub omml: Option<String>,
    /// Stored payload of a picture anchor, when one could be read.
    pub payload: Option<Value>,
    /// OMML copy kept inside a legacy payload (`legacy_omml`).
    pub legacy_omml: Option<String>,
    /// LaTeX copy kept inside a legacy payload.
    pub latex: Option<String>,
    /// AST copy kept inside a legacy payload.
    pub ast: Option<Value>,
    range_start: usize,
    range_end: usize,
    replace_whole: bool,
    insert_at: Option<usize>,
    reuse_shape_id: bool,
    companion: Option<CompanionRef>,
    old_media_rels: Vec<String>,
    old_media_parts: Vec<String>,
}

/// Result of converting one legacy equation.
#[derive(Debug, Clone)]
pub struct ConvertedSlideEquation {
    pub slide: usize,
    pub part: String,
    pub anchor: SlideAnchorKind,
    pub id: String,
    pub latex: String,
    pub numbered: bool,
    pub number_text: Option<String>,
    pub x_emu: i64,
    pub y_emu: i64,
    pub width_emu: i64,
    pub height_emu: i64,
    pub ole_part: String,
    pub media_part: String,
    pub ole_relationship: String,
    pub picture_relationship: String,
}

#[derive(Debug, Clone)]
struct CompanionRef {
    shape_id: u32,
    x: i64,
    y: i64,
    cx: i64,
    cy: i64,
    range_start: usize,
    range_end: usize,
}

struct CompanionInfo {
    eq_id: String,
    shape_id: u32,
    x: i64,
    y: i64,
    cx: i64,
    cy: i64,
    range_start: usize,
    range_end: usize,
}

struct MathEntry<'a, 'i> {
    math: Node<'a, 'i>,
    top: Node<'a, 'i>,
    shape: Node<'a, 'i>,
    wrapper_start: usize,
    wrapper_end: usize,
}

fn attr_local<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
    node.attributes()
        .find(|a| a.name() == name)
        .map(|a| a.value())
}

fn attr_r<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
    node.attributes()
        .find(|a| a.name() == name && a.namespace() == Some(NS_R))
        .map(|a| a.value())
        .or_else(|| attr_local(node, &format!("r:{name}")))
}

fn local<'a>(node: Node<'a, '_>) -> &'a str {
    node.tag_name().name()
}

fn ns<'a>(node: Node<'a, '_>) -> &'a str {
    node.tag_name().namespace().unwrap_or("")
}

fn is_elem(node: Node<'_, '_>, namespace: &str, name: &str) -> bool {
    node.is_element() && local(node) == name && ns(node) == namespace
}

fn c_nv_pr<'a, 'i>(node: Node<'a, 'i>) -> Option<Node<'a, 'i>> {
    node.descendants()
        .find(|n| is_elem(*n, NS_P, "cNvPr") || is_elem(*n, NS_A, "cNvPr"))
}

fn shape_geometry(node: Node<'_, '_>) -> (i64, i64, i64, i64) {
    let xfrm = if local(node) == "graphicFrame" {
        node.children().find(|n| is_elem(*n, NS_P, "xfrm"))
    } else {
        node.children()
            .find(|n| is_elem(*n, NS_P, "spPr"))
            .and_then(|sppr| sppr.children().find(|n| is_elem(*n, NS_A, "xfrm")))
    };
    let xfrm = xfrm.or_else(|| {
        node.descendants()
            .find(|n| is_elem(*n, NS_A, "xfrm") || is_elem(*n, NS_P, "xfrm"))
    });
    let Some(xfrm) = xfrm else {
        return (DEFAULT_X_EMU, DEFAULT_Y_EMU, 0, 0);
    };
    let off = xfrm.children().find(|n| is_elem(*n, NS_A, "off"));
    let ext = xfrm.children().find(|n| is_elem(*n, NS_A, "ext"));
    let x = off
        .and_then(|n| attr_local(n, "x"))
        .and_then(|v| v.parse::<i64>().ok())
        .unwrap_or(DEFAULT_X_EMU);
    let y = off
        .and_then(|n| attr_local(n, "y"))
        .and_then(|v| v.parse::<i64>().ok())
        .unwrap_or(DEFAULT_Y_EMU);
    let cx = ext
        .and_then(|n| attr_local(n, "cx"))
        .and_then(|v| v.parse::<i64>().ok())
        .unwrap_or(0);
    let cy = ext
        .and_then(|n| attr_local(n, "cy"))
        .and_then(|v| v.parse::<i64>().ok())
        .unwrap_or(0);
    (x, y, cx.max(0), cy.max(0))
}

fn shape_id(node: Node<'_, '_>) -> u32 {
    c_nv_pr(node)
        .and_then(|n| attr_local(n, "id"))
        .and_then(|v| v.parse::<u32>().ok())
        .unwrap_or(0)
}

fn shape_name(node: Node<'_, '_>) -> String {
    c_nv_pr(node)
        .and_then(|n| attr_local(n, "name"))
        .unwrap_or("")
        .to_string()
}

fn shape_descr(node: Node<'_, '_>) -> String {
    c_nv_pr(node)
        .and_then(|n| attr_local(n, "descr"))
        .unwrap_or("")
        .to_string()
}

fn is_crockford_core(text: &str) -> bool {
    const ALPHABET: &str = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
    text.len() == 12 && text.bytes().all(|b| ALPHABET.contains(b as char))
}

fn id_from_core(core: &str) -> Option<String> {
    let core = core.trim();
    if let Some(id) = crate::scan::find_eq_id(core) {
        return Some(id);
    }
    let core = core.strip_prefix("eq_").unwrap_or(core);
    let core = core.split(|c: char| !c.is_ascii_alphanumeric()).next().unwrap_or(core);
    if is_crockford_core(core) {
        Some(format!("eq_{core}"))
    } else {
        None
    }
}

fn companion_id(name: &str, descr: &str) -> Option<String> {
    for prefix in ["feqnum_", "eqnum_", "meqnum_"] {
        if let Some(rest) = name.strip_prefix(prefix) {
            return id_from_core(rest);
        }
    }
    for prefix in ["Formularly Equation Number ", "Equation number for ", "Equation number "] {
        if let Some(rest) = name.strip_prefix(prefix) {
            return id_from_core(rest);
        }
        if let Some(rest) = descr.strip_prefix(prefix) {
            return id_from_core(rest);
        }
    }
    None
}

fn payload_numbered(payload: Option<&Value>) -> bool {
    let Some(payload) = payload else {
        return false;
    };
    let Some(numbering) = payload.get("numbering") else {
        return false;
    };
    match numbering {
        Value::Null => false,
        Value::Bool(enabled) => *enabled,
        Value::Object(map) => map
            .get("enabled")
            .and_then(Value::as_bool)
            .unwrap_or(true),
        _ => false,
    }
}

fn trailing_number(text: &str) -> bool {
    let trimmed = text.trim_end();
    let Some(close) = trimmed.chars().last() else {
        return false;
    };
    let open = match close {
        ')' => '(',
        ']' => '[',
        _ => return false,
    };
    let Some(idx) = trimmed.rfind(open) else {
        return false;
    };
    let inner = trimmed[idx + 1..trimmed.len() - close.len_utf8()].trim();
    !inner.is_empty()
        && inner
            .chars()
            .all(|c| c.is_ascii_digit() || c == '.' || c == '-')
}

fn text_without_number(text: &str) -> &str {
    let trimmed = text.trim_end();
    if trailing_number(trimmed) {
        let open = match trimmed.chars().last() {
            Some(')') => '(',
            Some(']') => '[',
            _ => return trimmed,
        };
        if let Some(idx) = trimmed.rfind(open) {
            return trimmed[..idx].trim();
        }
    }
    trimmed.trim()
}

fn detect_font_pt(node: Node<'_, '_>) -> Option<f64> {
    let mut values: Vec<f64> = Vec::new();
    for d in node.descendants() {
        if !d.is_element() {
            continue;
        }
        if let Some(sz) = attr_local(d, "sz") {
            if let Ok(value) = sz.parse::<f64>() {
                if (100.0..=9600.0).contains(&value) {
                    values.push(value / 100.0);
                }
            }
        }
        if local(d) == "sz" {
            if let Some(val) = attr_local(d, "val") {
                if let Ok(value) = val.parse::<f64>() {
                    if (12.0..=192.0).contains(&value) {
                        values.push(value / 2.0);
                    }
                }
            }
        }
    }
    values.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    values.last().copied().map(|v| v.clamp(6.0, 96.0))
}

fn inside_math(node: Node<'_, '_>) -> bool {
    node.ancestors().any(|a| {
        a.is_element()
            && ns(a) == NS_M
            && matches!(local(a), "oMath" | "oMathPara")
    })
}

fn text_outside_math(node: Node<'_, '_>) -> String {
    let mut out = String::new();
    for d in node.descendants() {
        if is_elem(d, NS_A, "t") && !inside_math(d) {
            if let Some(text) = d.text() {
                out.push_str(text);
            }
        }
    }
    out
}

fn has_table(node: Node<'_, '_>) -> bool {
    node.descendants().any(|n| is_elem(n, NS_A, "tbl"))
}

fn effective_top<'a, 'i>(node: Node<'a, 'i>) -> Option<(Node<'a, 'i>, Node<'a, 'i>)> {
    let shape = node.ancestors().find(|a| {
        a.is_element()
            && ns(*a) == NS_P
            && matches!(local(*a), "sp" | "graphicFrame")
    })?;
    let alt = node.ancestors().find(|a| {
        a.is_element() && ns(*a) == NS_MC && local(*a) == "AlternateContent"
    });
    let top = alt.filter(|alt| alt.range().start <= shape.range().start).unwrap_or(shape);
    Some((top, shape))
}

fn scan_slide(
    slide_index: usize,
    part: &str,
    xml: &str,
    package: &Package,
    store: &BTreeMap<String, Value>,
    mtef: &BTreeMap<String, Value>,
) -> Result<Vec<LegacySlideEquation>> {
    let (parse_text, base) = match xml.strip_prefix('\u{feff}') {
        Some(rest) => (rest, xml.len() - rest.len()),
        None => (xml, 0usize),
    };
    let Ok(doc) = roxmltree::Document::parse(parse_text) else {
        return Ok(Vec::new());
    };

    // Index companion number shapes (`feqnum_<core>` or the canonical name).
    let mut companions: Vec<CompanionInfo> = Vec::new();
    for node in doc.descendants() {
        if !is_elem(node, NS_P, "sp") || inside_math(node) {
            continue;
        }
        let name = shape_name(node);
        let descr = shape_descr(node);
        let Some(eq_id) = companion_id(&name, &descr) else {
            continue;
        };
        let (x, y, cx, cy) = shape_geometry(node);
        companions.push(CompanionInfo {
            eq_id,
            shape_id: shape_id(node),
            x,
            y,
            cx,
            cy,
            range_start: node.range().start + base,
            range_end: node.range().end + base,
        });
    }

    let mut found: Vec<LegacySlideEquation> = Vec::new();
    let mut index = 0usize;

    // Office Math anchors.
    let mut math_entries: Vec<MathEntry<'_, '_>> = Vec::new();
    for node in doc.descendants() {
        if !node.is_element() || ns(node) != NS_M {
            continue;
        }
        let name = local(node);
        if name != "oMathPara" && name != "oMath" {
            continue;
        }
        if name == "oMath"
            && node
                .ancestors()
                .any(|a| is_elem(a, NS_M, "oMathPara"))
        {
            continue;
        }
        let Some((top, shape)) = effective_top(node) else {
            continue;
        };
        let wrapper = node
            .ancestors()
            .find(|a| is_elem(*a, NS_A14, "m"))
            .filter(|a| a.range().start >= shape.range().start);
        let (wrapper_start, wrapper_end) = match wrapper {
            Some(w) => (w.range().start + base, w.range().end + base),
            None => (node.range().start + base, node.range().end + base),
        };
        math_entries.push(MathEntry {
            math: node,
            top,
            shape,
            wrapper_start,
            wrapper_end,
        });
    }

    // Group math entries by their top anchor element.
    let mut groups: BTreeMap<(usize, usize), Vec<MathEntry<'_, '_>>> = BTreeMap::new();
    for entry in math_entries {
        let range = entry.top.range();
        groups
            .entry((range.start + base, range.end + base))
            .or_default()
            .push(entry);
    }

    for ((top_start, top_end), entries) in groups {
        let shape = entries[0].shape;
        let shape_start = shape.range().start + base;
        let top_is_alt = local(entries[0].top) == "AlternateContent";
        let name = shape_name(shape);
        let descr = shape_descr(shape);
        let eq_id = crate::scan::find_eq_id(&name)
            .or_else(|| crate::scan::find_eq_id(&descr));
        let payload = eq_id.as_deref().and_then(|id| store.get(id).cloned());
        let companion = eq_id
            .as_deref()
            .and_then(|id| companions.iter().find(|c| c.eq_id == id))
            .map(|c| CompanionRef {
                shape_id: c.shape_id,
                x: c.x,
                y: c.y,
                cx: c.cx,
                cy: c.cy,
                range_start: c.range_start,
                range_end: c.range_end,
            });
        let outside = text_outside_math(shape);
        let has_text = !text_without_number(&outside).is_empty();
        let dedicated = top_is_alt
            || (!has_text && !has_table(shape))
            || entries.len() > 1;
        let numbered = payload_numbered(payload.as_ref())
            || companion.is_some()
            || trailing_number(&outside);
        let (sx, sy, scx, scy) = shape_geometry(shape);
        let legacy_shape_id = shape_id(shape);
        let preserve_size = dedicated && name.starts_with("Formularly Equation ") && scx > 0 && scy > 0;
        let count = entries.len() as i64;
        for (i, entry) in entries.into_iter().enumerate() {
            index += 1;
            let display = local(entry.math) == "oMathPara";
            let (ox, oy, ocx, ocy) = if dedicated {
                if count > 1 && scy > 0 {
                    (
                        sx,
                        sy + (scy * i as i64) / count,
                        if scx > 0 { scx } else { DEFAULT_CX_EMU },
                        (scy / count).max(1),
                    )
                } else {
                    (
                        sx,
                        sy,
                        if scx > 0 { scx } else { DEFAULT_CX_EMU },
                        if scy > 0 { scy } else { DEFAULT_CY_EMU },
                    )
                }
            } else {
                (
                    sx,
                    if count > 1 && scy > 0 {
                        sy + (scy * i as i64) / count
                    } else {
                        sy
                    },
                    scx.max(DEFAULT_CX_EMU),
                    if count > 1 && scy > 0 {
                        (scy / count).max(1)
                    } else {
                        scy.max(DEFAULT_CY_EMU)
                    },
                )
            };
            let omml = xml[entry.math.range().start + base..entry.math.range().end + base]
                .to_string();
            let (range_start, range_end, replace_whole, insert_at) = if dedicated {
                (top_start, top_end, true, None)
            } else {
                (
                    entry.wrapper_start,
                    entry.wrapper_end,
                    false,
                    Some(shape_start),
                )
            };
            found.push(LegacySlideEquation {
                slide: slide_index,
                part: part.to_string(),
                index,
                anchor: SlideAnchorKind::Omml,
                equation_id: eq_id.clone(),
                display,
                numbered,
                number: None,
                display_number: None,
                shape_id: legacy_shape_id,
                shape_name: name.clone(),
                x_emu: ox,
                y_emu: oy,
                width_emu: ocx,
                height_emu: ocy,
                preserve_size,
                font_pt: detect_font_pt(entry.math),
                omml: Some(omml),
                payload: payload.clone(),
                legacy_omml: None,
                latex: None,
                ast: None,
                range_start,
                range_end,
                replace_whole,
                insert_at,
                reuse_shape_id: dedicated && count == 1 && legacy_shape_id > 0,
                companion: if dedicated { companion.clone() } else { None },
                old_media_rels: Vec::new(),
                old_media_parts: Vec::new(),
            });
        }
    }

    // Legacy picture anchors (`p:pic` named `Formularly Equation eq_…`).
    for node in doc.descendants() {
        if !is_elem(node, NS_P, "pic") {
            continue;
        }
        if node
            .ancestors()
            .any(|a| is_elem(a, NS_MC, "Fallback"))
        {
            continue;
        }
        let name = shape_name(node);
        let descr = shape_descr(node);
        let is_formularly = name.starts_with("Formularly Equation ")
            || name.starts_with("Equation image ")
            || descr.to_ascii_lowercase().contains("formularly equation");
        if !is_formularly {
            continue;
        }
        let eq_id = crate::scan::find_eq_id(&name)
            .or_else(|| crate::scan::find_eq_id(&descr));
        let Some(eq_id) = eq_id else {
            continue;
        };
        // The fallback picture inside an OLE object is not an anchor.
        if node
            .ancestors()
            .any(|a| is_elem(a, NS_P, "oleObj"))
        {
            continue;
        }
        let (x, y, cx, cy) = shape_geometry(node);
        let mut old_media_rels: Vec<String> = Vec::new();
        let mut old_media_parts: Vec<String> = Vec::new();
        let mut payload: Option<Value> = store.get(&eq_id).cloned();
        let rels = package.relationships(part).unwrap_or_default();
        for d in node.descendants() {
            if !d.is_element() {
                continue;
            }
            let rid = if is_elem(d, NS_A, "blip") {
                attr_r(d, "embed")
            } else if local(d) == "svgBlip" {
                attr_r(d, "embed")
            } else {
                None
            };
            let Some(rid) = rid else { continue };
            if !old_media_rels.iter().any(|r| r == rid) {
                old_media_rels.push(rid.to_string());
            }
            if let Some(rel) = rels.iter().find(|r| r.id == rid) {
                let target_part = resolve_target(part, &rel.target);
                if !old_media_parts.iter().any(|p| p == &target_part) {
                    old_media_parts.push(target_part.clone());
                }
                if payload.is_none() {
                    if let Some(bytes) = package.get(&target_part) {
                        if target_part.ends_with(".png") {
                            payload = crate::scan::extract_png_payload(bytes);
                        } else if target_part.ends_with(".svg") {
                            payload = crate::scan::extract_svg_payload(bytes);
                        }
                    }
                }
            }
        }
        let companion = companions.iter().find(|c| c.eq_id == eq_id).map(|c| CompanionRef {
            shape_id: c.shape_id,
            x: c.x,
            y: c.y,
            cx: c.cx,
            cy: c.cy,
            range_start: c.range_start,
            range_end: c.range_end,
        });
        let numbered = companion.is_some() || payload_numbered(payload.as_ref());
        let display = payload
            .as_ref()
            .and_then(|p| p.get("kind"))
            .and_then(Value::as_str)
            != Some("inline");
        let legacy_omml = payload
            .as_ref()
            .and_then(|p| p.get("legacy_omml"))
            .and_then(Value::as_str)
            .filter(|s| !s.trim().is_empty())
            .map(str::to_string);
        let latex = payload
            .as_ref()
            .and_then(|p| p.get("latex"))
            .and_then(Value::as_str)
            .map(str::to_string);
        let ast = payload
            .as_ref()
            .and_then(|p| p.get("ast"))
            .filter(|v| v.is_object())
            .cloned();
        index += 1;
        found.push(LegacySlideEquation {
            slide: slide_index,
            part: part.to_string(),
            index,
            anchor: SlideAnchorKind::Picture,
            equation_id: Some(eq_id.clone()),
            display,
            numbered,
            number: None,
            display_number: None,
            shape_id: shape_id(node),
            shape_name: name,
            x_emu: x,
            y_emu: y,
            width_emu: if cx > 0 { cx } else { DEFAULT_CX_EMU },
            height_emu: if cy > 0 { cy } else { DEFAULT_CY_EMU },
            preserve_size: true,
            font_pt: None,
            omml: None,
            payload,
            legacy_omml,
            latex,
            ast,
            range_start: node.range().start + base,
            range_end: node.range().end + base,
            replace_whole: true,
            insert_at: None,
            reuse_shape_id: shape_id(node) > 0,
            companion,
            old_media_rels,
            old_media_parts,
        });
    }

    // DSMT OLE equation objects (`Equation.DSMT4` and related ProgIDs).
    if !mtef.is_empty() {
        let rels = package.relationships(part).unwrap_or_default();
        for node in doc.descendants() {
            if !is_elem(node, NS_P, "graphicFrame") {
                continue;
            }
            let ole = node.descendants().find(|d| {
                d.is_element()
                    && local(*d) == "oleObj"
                    && d.attribute("progId")
                        .map(|value| {
                            matches!(
                                value,
                                "Equation.DSMT4"
                                    | "Equation.DSMT36"
                                    | "Equation.3"
                                    | "Equation.2"
                                    | "Equation"
                                    | "DSEquations"
                            )
                        })
                        .unwrap_or(false)
            });
            let Some(ole) = ole else { continue };
            let Some(ole_rid) = attr_r(ole, "id") else { continue };
            let Some(rel) = rels.iter().find(|r| r.id == ole_rid) else { continue };
            let embedding_part = resolve_target(part, &rel.target);
            let Some(payload) = mtef.get(&embedding_part).cloned() else {
                continue;
            };
            let (x, y, cx, cy) = shape_geometry(node);
            let name = shape_name(node);
            let legacy_shape = shape_id(node);
            let mut old_media_rels = vec![ole_rid.to_string()];
            let mut old_media_parts = vec![embedding_part.clone()];
            for d in node.descendants() {
                if !d.is_element() {
                    continue;
                }
                if is_elem(d, NS_A, "blip") {
                    if let Some(rid) = attr_r(d, "embed") {
                        if !old_media_rels.iter().any(|r| r == rid) {
                            old_media_rels.push(rid.to_string());
                        }
                        if let Some(image_rel) = rels.iter().find(|r| r.id == rid) {
                            let target_part = resolve_target(part, &image_rel.target);
                            if !old_media_parts.iter().any(|p| p == &target_part) {
                                old_media_parts.push(target_part);
                            }
                        }
                    }
                }
            }
            let eq_id = payload
                .get("id")
                .and_then(Value::as_str)
                .map(str::to_string);
            let latex = payload
                .get("latex")
                .and_then(Value::as_str)
                .map(str::to_string);
            let ast = payload
                .get("ast")
                .filter(|v| v.is_object())
                .cloned();
            index += 1;
            found.push(LegacySlideEquation {
                slide: slide_index,
                part: part.to_string(),
                index,
                anchor: SlideAnchorKind::Mtef,
                equation_id: eq_id,
                display: true,
                numbered: false,
                number: None,
                display_number: None,
                shape_id: legacy_shape,
                shape_name: name,
                x_emu: x,
                y_emu: y,
                width_emu: if cx > 0 { cx } else { DEFAULT_CX_EMU },
                height_emu: if cy > 0 { cy } else { DEFAULT_CY_EMU },
                preserve_size: true,
                font_pt: None,
                omml: None,
                payload: Some(payload),
                legacy_omml: None,
                latex,
                ast,
                range_start: node.range().start + base,
                range_end: node.range().end + base,
                replace_whole: true,
                insert_at: None,
                reuse_shape_id: legacy_shape > 0,
                companion: None,
                old_media_rels,
                old_media_parts,
            });
        }
    }

    found.sort_by_key(|eq| eq.range_start);
    Ok(found)
}

/// One equation store record read from a package `customXml` part.
fn read_store_payloads(package: &Package) -> BTreeMap<String, Value> {
    let mut out = BTreeMap::new();
    let names: Vec<String> = package
        .names()
        .filter(|name| {
            name.starts_with("customXml/")
                && name.ends_with(".xml")
                && !name.contains("/_rels/")
                && !name.contains("itemProps")
        })
        .map(str::to_string)
        .collect();
    for name in names {
        let Some(text) = package.get_text(&name) else {
            continue;
        };
        if !(text.contains("<meq:equations") || text.contains("<feq:equations")) {
            continue;
        }
        let trimmed = text.trim_start_matches('\u{feff}');
        let Ok(doc) = roxmltree::Document::parse(trimmed) else {
            continue;
        };
        for node in doc.root_element().children().filter(|n| n.is_element()) {
            if local(node) != "equation" {
                continue;
            }
            let id_attr = node.attribute("id").unwrap_or("").to_string();
            let mut payload: Option<Value> = None;
            for child in node.children().filter(|n| n.is_element()) {
                if local(child) == "payload" {
                    let text: String = child
                        .children()
                        .filter_map(|n| n.text())
                        .collect::<String>();
                    if let Ok(value) = serde_json::from_str::<Value>(text.trim()) {
                        if value.is_object() {
                            payload = Some(value);
                        }
                    }
                }
            }
            if payload.is_none() {
                let mut map = serde_json::Map::new();
                if !id_attr.is_empty() {
                    map.insert("id".into(), Value::String(id_attr.clone()));
                }
                for key in ["kind", "source"] {
                    if let Some(value) = node.attribute(key) {
                        map.insert(key.into(), Value::String(value.to_string()));
                    }
                }
                if let Some(rev) = node
                    .attribute("rev")
                    .and_then(|v| v.parse::<i64>().ok())
                {
                    map.insert("rev".into(), serde_json::json!(rev));
                }
                for child in node.children().filter(|n| n.is_element()) {
                    let text: String = child
                        .children()
                        .filter_map(|n| n.text())
                        .collect::<String>();
                    let text = text.trim();
                    match local(child) {
                        "ast" | "style" | "numbering" | "anchor" | "assets" | "extra"
                        | "rendered" => {
                            if let Ok(value) = serde_json::from_str::<Value>(text) {
                                map.insert(local(child).to_string(), value);
                            }
                        }
                        "latex" | "legacy_omml" => {
                            map.insert(local(child).to_string(), Value::String(text.to_string()));
                        }
                        _ => {}
                    }
                }
                payload = Some(Value::Object(map));
            }
            if let Some(payload) = payload {
                let id = payload
                    .get("id")
                    .and_then(Value::as_str)
                    .map(str::to_string)
                    .filter(|s| !s.is_empty())
                    .unwrap_or(id_attr);
                if !id.is_empty() {
                    out.insert(id, payload);
                }
            }
        }
    }
    out
}

fn store_part_name(package: &Package) -> Option<String> {
    let mut names: Vec<String> = package
        .names()
        .filter(|name| {
            name.starts_with("customXml/")
                && name.ends_with(".xml")
                && !name.contains("/_rels/")
                && !name.contains("itemProps")
        })
        .map(str::to_string)
        .collect();
    names.sort();
    for name in names {
        if let Some(text) = package.get_text(&name) {
            if text.contains("<meq:equations")
                || text.contains("<feq:equations")
                || (text.contains("<equations") && text.contains("urn:"))
            {
                return Some(name);
            }
        }
    }
    None
}

fn write_store(package: &mut Package, payloads: &BTreeMap<String, Value>) -> Result<String> {
    let store_part = store_part_name(package).unwrap_or_else(|| "customXml/item1.xml".to_string());
    let index = store_part
        .strip_prefix("customXml/item")
        .and_then(|rest| rest.strip_suffix(".xml"))
        .and_then(|num| num.parse::<usize>().ok())
        .unwrap_or(1);
    let values: Vec<Value> = payloads.values().cloned().collect();
    let xml = crate::store::build_store_xml(&values)
        .map_err(|error| PptxError::Invalid(format!("equation store: {error}")))?;
    package.set_text(&store_part, &xml);
    package.ensure_override_type(&store_part, "application/xml")?;
    let props_part = format!("customXml/itemProps{index}.xml");
    let props = crate::store::build_item_props_xml("{7B6E4E1C-2A4F-4C9D-9E63-1B6F0F1A0C21}");
    package.set_text(&props_part, &props);
    package.ensure_override_type(&props_part, CT_CUSTOM_XML_PROPS)?;
    let rels_part = format!("customXml/_rels/item{index}.xml.rels");
    package.set_text(&rels_part, &crate::store::build_item_rels_xml(index));
    package.ensure_media_type(&rels_part, "rels", CT_RELS)?;
    let rid = package.add_relationship("ppt/presentation.xml", RT_CUSTOM_XML, &store_part)?;
    if let Some(presentation) = package.get_text("ppt/presentation.xml") {
        if !presentation.contains("<p:custDataLst") {
            let cust = format!("<p:custDataLst><p:custData r:id=\"{}\"/></p:custDataLst>", rid);
            let updated = if let Some(pos) = presentation.find("<p:defaultTextStyle") {
                format!("{}{}{}", &presentation[..pos], cust, &presentation[pos..])
            } else if let Some(pos) = presentation.rfind("</p:presentation>") {
                format!("{}{}{}", &presentation[..pos], cust, &presentation[pos..])
            } else {
                presentation.clone()
            };
            package.set_text("ppt/presentation.xml", &updated);
        }
    }
    Ok(store_part)
}

impl PptxDeck {
    /// Find every legacy equation (Office Math or picture anchor) on the slides.
    pub fn find_legacy_equations(&self) -> Result<Vec<LegacySlideEquation>> {
        let store = read_store_payloads(&self.package);
        let mut out = Vec::new();
        let mut number = 0usize;
        for (index, slide) in self.slides.iter().enumerate() {
            let xml = insert_shapes(&slide.base_xml, &slide.shapes)?;
            let mut found = scan_slide(index, &slide.part, &xml, &self.package, &store, &BTreeMap::new())?;
            for eq in &mut found {
                if eq.numbered {
                    number += 1;
                    eq.number = Some(number);
                    eq.display_number = Some(format!("({number})"));
                }
            }
            out.extend(found);
        }
        Ok(out)
    }

    /// Replace every legacy slide equation with a Formularly own OLE picture
    /// frame.  `build` turns a discovered legacy equation into the equation to
    /// embed; returning `Ok(None)` leaves that anchor untouched.
    ///
    /// Numbered equations are renumbered sequentially in slide order and get
    /// canonical companion number boxes (`(1)`, `(2)`, …).  Surrounding shapes
    /// and text stay in place.
    pub fn convert_legacy_equations<F>(&mut self, build: F) -> Result<Vec<ConvertedSlideEquation>>
    where
        F: FnMut(&LegacySlideEquation) -> Result<Option<PptxEquation>>,
    {
        self.convert_legacy_equations_with_mtef(&BTreeMap::new(), build)
    }

    /// Like [`Self::convert_legacy_equations`], also converting DSMT OLE
    /// objects whose sealed Formularly payloads are supplied keyed by their
    /// embedding part name.
    pub fn convert_legacy_equations_with_mtef<F>(
        &mut self,
        mtef: &BTreeMap<String, Value>,
        mut build: F,
    ) -> Result<Vec<ConvertedSlideEquation>>
    where
        F: FnMut(&LegacySlideEquation) -> Result<Option<PptxEquation>>,
    {
        for slide in &mut self.slides {
            if !slide.shapes.is_empty() {
                let merged = insert_shapes(&slide.base_xml, &slide.shapes)?;
                slide.base_xml = merged;
                slide.shapes.clear();
            }
        }
        let xmls: Vec<(usize, String, String)> = self
            .slides
            .iter()
            .enumerate()
            .map(|(index, slide)| (index, slide.part.clone(), slide.base_xml.clone()))
            .collect();
        let store = read_store_payloads(&self.package);
        let mut plans: Vec<LegacySlideEquation> = Vec::new();
        let mut number = 0usize;
        for (index, part, xml) in &xmls {
            let mut found = scan_slide(*index, part, xml, &self.package, &store, mtef)?;
            for eq in &mut found {
                if eq.numbered {
                    number += 1;
                    eq.number = Some(number);
                    eq.display_number = Some(format!("({number})"));
                }
            }
            plans.extend(found);
        }

        let mut updated_store = store.clone();
        let mut edits: BTreeMap<(usize, usize, usize), String> = BTreeMap::new();
        let mut cleanup: BTreeMap<usize, (BTreeSet<String>, BTreeSet<String>)> = BTreeMap::new();
        let mut results: Vec<ConvertedSlideEquation> = Vec::new();
        let mut converted_any = false;

        for legacy in &plans {
            let Some(equation) = build(legacy)? else {
                continue;
            };
            converted_any = true;
            let slide = legacy.slide;
            let shape_id = if legacy.reuse_shape_id && legacy.shape_id > 0 {
                legacy.shape_id
            } else {
                self.next_shape_id(slide)?
            };

            let (natural_cx, natural_cy) = equation.size_emu();
            let (natural_cx, natural_cy) = (natural_cx.max(1), natural_cy.max(1));
            let (cx, cy) = if legacy.preserve_size && legacy.width_emu > 0 && legacy.height_emu > 0 {
                (legacy.width_emu, legacy.height_emu)
            } else {
                (natural_cx, natural_cy)
            };
            let (x, y) = if legacy.preserve_size {
                (legacy.x_emu, legacy.y_emu)
            } else if legacy.width_emu > cx || legacy.height_emu > cy {
                let dx = if legacy.width_emu > cx && legacy.width_emu > 0 {
                    (legacy.width_emu - cx) / 2
                } else {
                    0
                };
                let dy = if legacy.height_emu > cy && legacy.height_emu > 0 {
                    (legacy.height_emu - cy) / 2
                } else {
                    0
                };
                (legacy.x_emu + dx, legacy.y_emu + dy)
            } else {
                (legacy.x_emu, legacy.y_emu)
            };

            let ole_part = self
                .package
                .next_part_name("ppt/embeddings", "oleObject", "bin");
            let ole_bytes = equation_ole_bytes(&equation)?;
            self.package.set(&ole_part, ole_bytes);
            self.package.ensure_override_type(&ole_part, CT_OLE_OBJECT)?;

            let ext = equation.picture.format.extension();
            let media_part = self
                .package
                .next_part_name("ppt/media", "image", ext);
            self.package
                .set(&media_part, equation.picture.data.clone());
            self.package.ensure_media_type(
                &media_part,
                ext,
                equation.picture.format.content_type(),
            )?;

            let ole_rid = self
                .package
                .add_relationship(&legacy.part, RT_OLE_OBJECT, &ole_part)?;
            let pic_rid = self
                .package
                .add_relationship(&legacy.part, RT_IMAGE, &media_part)?;
            let tags_part = self
                .package
                .next_part_name("ppt/tags", "tag", "xml");
            self.package
                .set_text(&tags_part, &equation_tags_xml(&equation)?);
            self.package
                .ensure_override_type(&tags_part, CT_TAGS)?;
            let tags_rid = self
                .package
                .add_relationship(&legacy.part, RT_TAGS, &tags_part)?;

            let alt = equation.alt_text.clone().unwrap_or_else(|| {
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
                x,
                y,
                cx,
                cy,
                &ole_rid,
                &pic_rid,
                Some(&tags_rid),
            );

            let mut companion_xml: Option<String> = None;
            if legacy.numbered {
                let display = legacy
                    .display_number
                    .clone()
                    .unwrap_or_else(|| "(1)".to_string());
                let (cid, cname, comp_x, comp_y, comp_cx, comp_cy) = match &legacy.companion {
                    Some(comp) => (
                        comp.shape_id,
                        format!("Formularly Equation Number {}", equation.id),
                        comp.x,
                        comp.y,
                        if comp.cx > 0 { comp.cx } else { NUMBER_BOX_WIDTH_EMU },
                        if comp.cy > 0 { comp.cy } else { cy },
                    ),
                    None => (
                        self.next_shape_id(slide)?,
                        format!("Formularly Equation Number {}", equation.id),
                        self.slide_width - SLIDE_MARGIN_EMU - NUMBER_BOX_WIDTH_EMU,
                        y,
                        NUMBER_BOX_WIDTH_EMU,
                        cy,
                    ),
                };
                companion_xml = Some(text_box_xml(
                    cid,
                    &cname,
                    Some(&format!("Equation number {display}")),
                    comp_x,
                    comp_y,
                    comp_cx,
                    comp_cy,
                    &display,
                    DEFAULT_NUMBER_FONT_PT,
                    false,
                    "r",
                    "ctr",
                    "none",
                ));
            }

            if legacy.replace_whole {
                let key = (slide, legacy.range_start, legacy.range_end);
                let entry = edits.entry(key).or_default();
                entry.push_str(&frame);
                if let Some(comp) = &legacy.companion {
                    if let Some(comp_xml) = &companion_xml {
                        edits
                            .entry((slide, comp.range_start, comp.range_end))
                            .or_default()
                            .push_str(comp_xml);
                    }
                } else if let Some(comp_xml) = &companion_xml {
                    entry.push_str(comp_xml);
                }
            } else {
                edits
                    .entry((slide, legacy.range_start, legacy.range_end))
                    .or_default();
                let insert_at = legacy.insert_at.unwrap_or(legacy.range_start);
                let entry = edits.entry((slide, insert_at, insert_at)).or_default();
                entry.push_str(&frame);
                if let Some(comp) = &legacy.companion {
                    if let Some(comp_xml) = &companion_xml {
                        edits
                            .entry((slide, comp.range_start, comp.range_end))
                            .or_default()
                            .push_str(comp_xml);
                    }
                } else if let Some(comp_xml) = &companion_xml {
                    entry.push_str(comp_xml);
                }
            }

            // Legacy picture anchors carry PNG/SVG parts and relationships
            // that the OLE frame replaces.
            if matches!(legacy.anchor, SlideAnchorKind::Picture | SlideAnchorKind::Mtef) {
                let cleanup_entry = cleanup.entry(slide).or_default();
                for rid in &legacy.old_media_rels {
                    cleanup_entry.0.insert(rid.clone());
                }
                for part_name in &legacy.old_media_parts {
                    cleanup_entry.1.insert(part_name.clone());
                }
                let core = equation
                    .id
                    .strip_prefix("eq_")
                    .unwrap_or(&equation.id)
                    .to_string();
                let rels = self.package.relationships(&legacy.part)?;
                for rel in rels {
                    if rel.rel_type != RT_IMAGE {
                        continue;
                    }
                    let target = resolve_target(&legacy.part, &rel.target);
                    let file = target.rsplit('/').next().unwrap_or(&target);
                    if file.contains(&format!("feq_{core}"))
                        || file.contains(&format!("myeq_{core}"))
                    {
                        cleanup_entry.0.insert(rel.id.clone());
                        cleanup_entry.1.insert(target);
                    }
                }
            }

            if let Ok(payload) = serde_json::from_str::<Value>(&equation.payload_json) {
                updated_store.insert(equation.id.clone(), payload);
            }
            results.push(ConvertedSlideEquation {
                slide,
                part: legacy.part.clone(),
                anchor: legacy.anchor,
                id: equation.id.clone(),
                latex: equation.latex.clone(),
                numbered: legacy.numbered,
                number_text: if legacy.numbered {
                    legacy.display_number.clone()
                } else {
                    None
                },
                x_emu: x,
                y_emu: y,
                width_emu: cx,
                height_emu: cy,
                ole_part,
                media_part,
                ole_relationship: ole_rid,
                picture_relationship: pic_rid,
            });
        }

        if !converted_any {
            return Ok(results);
        }

        // Apply XML edits from the end of each slide towards the start.
        let mut keys: Vec<(usize, usize, usize)> = edits.keys().copied().collect();
        keys.sort_by(|a, b| {
            b.0.cmp(&a.0)
                .then(b.1.cmp(&a.1))
                .then(b.2.cmp(&a.2))
        });
        for key in keys {
            let Some(text) = edits.remove(&key) else {
                continue;
            };
            let (slide, start, end) = key;
            let xml = &mut self.slides[slide].base_xml;
            if start <= end && end <= xml.len() {
                xml.replace_range(start..end, &text);
            } else {
                return Err(PptxError::Invalid(format!(
                    "slide {} edit range {start}..{end} is outside the slide XML",
                    slide + 1
                )));
            }
        }

        // Drop the picture relationships and media parts made obsolete by the
        // conversion.
        for (slide, (rels, parts)) in cleanup {
            let slide_part = self.slides[slide].part.clone();
            for rel_id in rels {
                self.package.remove_relationship(&slide_part, &rel_id)?;
            }
            for part_name in parts {
                if !self.package.is_part_referenced(&part_name)? {
                    self.package.remove(&part_name);
                    let _ = self.package.remove_override_type(&part_name);
                }
            }
        }

        write_store(&mut self.package, &updated_store)?;
        Ok(results)
    }
}
