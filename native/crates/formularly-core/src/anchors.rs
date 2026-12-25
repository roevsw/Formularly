//! Identity grammar, unit conversion and anchor geometry for equation
//! objects.
//!
//! The numbers here are the ones written into the document XML:
//!
//! * Word lowers an inline run with `w:position` in half-points (negative
//!   lowers), and records the original size in `w:dxaOrig`/`w:dyaOrig` twips
//!   and the displayed size in EMU or points;
//! * PowerPoint places a picture with `a:off`/`a:ext` in EMU;
//! * a numbered display equation uses a centre tab at half the text width and
//!   a right tab at the right margin (or the cell width inside a table).

use serde_json::{json, Map, Value};

use crate::constants as C;
use crate::model::{render_derivations, round_half_up};

pub const WORD_INLINE_OLE: &str = "word.inline.ole";
pub const WORD_INLINE_DRAWING: &str = "word.inline.drawing";
pub const WORD_DISPLAY: &str = "word.display";
pub const PPT_PICTURE: &str = "powerpoint.picture";
pub const PPT_OLE: &str = "powerpoint.ole";

pub const ALL_ANCHOR_KINDS: &[&str] = &[
    WORD_INLINE_OLE,
    WORD_INLINE_DRAWING,
    WORD_DISPLAY,
    PPT_PICTURE,
    PPT_OLE,
];

fn check_id(eq_id: &str) -> Result<(), String> {
    if !C::is_valid_id(eq_id) {
        return Err(format!("invalid equation id {eq_id:?}"));
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Identity
// ---------------------------------------------------------------------------

pub fn tag_for(eq_id: &str) -> Result<String, String> {
    check_id(eq_id)?;
    Ok(format!("{}{}", C::TAG_PREFIX, eq_id))
}

/// Return `(id, is_legacy)` for a content-control tag, else `None`.
pub fn parse_tag(value: &str) -> Option<(String, bool)> {
    if let Some(rest) = value.strip_prefix(C::TAG_PREFIX) {
        if C::is_valid_id(rest) {
            return Some((rest.to_string(), false));
        }
        return None;
    }
    for prefix in C::LEGACY_TAG_PREFIXES {
        if let Some(rest) = value.strip_prefix(prefix) {
            if C::is_valid_id(rest) {
                return Some((rest.to_string(), true));
            }
        }
    }
    None
}

pub fn bookmark_for(eq_id: &str, numbered: bool) -> Result<String, String> {
    check_id(eq_id)?;
    let prefix = if numbered { C::NUMBER_BOOKMARK_PREFIX } else { C::BOOKMARK_PREFIX };
    let mut name = format!("{}{}", prefix, &eq_id[3..]);
    name.truncate(C::MAX_BOOKMARK_LENGTH);
    Ok(name)
}

/// Return `(id, numbered)` for one of our bookmarks, else `None`.
pub fn parse_bookmark(name: &str) -> Option<(String, bool)> {
    for (prefix, numbered) in [(C::NUMBER_BOOKMARK_PREFIX, true), (C::BOOKMARK_PREFIX, false)] {
        if let Some(core) = name.strip_prefix(prefix) {
            let candidate = format!("eq_{core}");
            if C::is_valid_id(&candidate) {
                return Some((candidate, numbered));
            }
        }
    }
    None
}

pub fn shape_name(eq_id: &str) -> Result<String, String> {
    check_id(eq_id)?;
    Ok(format!("{}{}", C::SHAPE_NAME_PREFIX, eq_id))
}

pub fn parse_shape_name(name: &str) -> Option<String> {
    let candidate = name.strip_prefix(C::SHAPE_NAME_PREFIX)?.trim();
    if C::is_valid_id(candidate) {
        Some(candidate.to_string())
    } else {
        None
    }
}

// ---------------------------------------------------------------------------
// Units and formatting
// ---------------------------------------------------------------------------

/// Format a point value with up to two decimals and no trailing zeros.
pub fn format_pt(value: f64) -> String {
    let text = format!("{:.2}", value);
    let text = text.trim_end_matches('0').trim_end_matches('.');
    if text.is_empty() || text == "-0" {
        "0".to_string()
    } else {
        text.to_string()
    }
}

pub fn vml_style(width_pt: f64, height_pt: f64) -> String {
    format!("width:{}pt;height:{}pt", format_pt(width_pt), format_pt(height_pt))
}

pub fn pt_to_twips(value_pt: f64) -> i64 {
    round_half_up(value_pt * C::TWIPS_PER_PT as f64)
}

pub fn twips_to_emu(value_twips: f64) -> i64 {
    round_half_up(value_twips * C::EMU_PER_TWIP as f64)
}

pub fn pt_to_emu(value_pt: f64) -> i64 {
    round_half_up(value_pt * C::EMU_PER_PT as f64)
}

pub fn emu_to_pt(value_emu: f64) -> f64 {
    value_emu / C::EMU_PER_PT as f64
}

/// `w:position` for an inline run whose picture has `depth_pt` below the
/// baseline.
pub fn baseline_half_points(depth_pt: f64) -> i64 {
    -round_half_up(depth_pt * C::HALF_POINTS_PER_PT as f64)
}

// ---------------------------------------------------------------------------
// Display geometry
// ---------------------------------------------------------------------------

pub fn text_width_twips(page_width_twips: Option<i64>, margin_left_twips: Option<i64>,
                        margin_right_twips: Option<i64>) -> i64 {
    let page = page_width_twips.unwrap_or(C::DEFAULT_PAGE_WIDTH_TWIPS);
    let left = margin_left_twips.unwrap_or(C::DEFAULT_MARGIN_TWIPS);
    let right = margin_right_twips.unwrap_or(C::DEFAULT_MARGIN_TWIPS);
    std::cmp::max(C::MIN_TEXT_WIDTH_TWIPS, page - left - right)
}

/// Centre and right tab stops for a display equation paragraph.
pub fn tab_positions(content_width_twips: i64) -> (i64, i64) {
    (content_width_twips / 2, content_width_twips)
}

/// Usable width inside a table cell, or `None` when the cell is too narrow.
pub fn cell_text_width_twips(cell_width_twips: i64, margin_left_twips: i64,
                             margin_right_twips: i64) -> Option<i64> {
    let width = cell_width_twips - margin_left_twips - margin_right_twips;
    if width < 720 {
        None
    } else {
        Some(width)
    }
}

// ---------------------------------------------------------------------------
// Anchor expectations
// ---------------------------------------------------------------------------

/// Every number an anchor must agree with for `payload`.
pub fn anchor_numbers(payload: &Value) -> Result<Value, String> {
    let render = payload.get("render").and_then(Value::as_object)
        .ok_or_else(|| "payload has no render record".to_string())?;
    let derived = render_derivations(&Value::Object(render.clone()));
    if derived.is_empty() {
        return Err("payload render record lacks point measurements".to_string());
    }
    let width_pt = render.get("width_pt").and_then(Value::as_f64)
        .ok_or_else(|| "payload render record lacks point measurements".to_string())?;
    let height_pt = render.get("height_pt").and_then(Value::as_f64)
        .ok_or_else(|| "payload render record lacks point measurements".to_string())?;
    let depth_pt = render.get("depth_pt").and_then(Value::as_f64)
        .ok_or_else(|| "payload render record lacks point measurements".to_string())?;
    let get = |key: &str| derived.get(key).cloned().unwrap_or(Value::Null);
    Ok(json!({
        "width_pt": width_pt,
        "height_pt": height_pt,
        "depth_pt": depth_pt,
        "position_half_points": get("baseline_half_points"),
        "dxa_orig": get("width_twips"),
        "dya_orig": get("height_twips"),
        "depth_twips": get("depth_twips"),
        "extent_cx": get("width_emu"),
        "extent_cy": get("height_emu"),
        "depth_emu": get("depth_emu"),
        "pixel_width": get("pixel_width"),
        "pixel_height": get("pixel_height"),
        "vml_style": vml_style(width_pt, height_pt),
    }))
}

/// Describe the XML values a writer must emit for one anchor profile.
pub fn expected_anchor(payload: &Value, anchor_kind: &str,
                       content_width_twips: Option<i64>) -> Result<Value, String> {
    if !ALL_ANCHOR_KINDS.contains(&anchor_kind) {
        return Err(format!("unknown anchor kind {anchor_kind:?}"));
    }
    let numbers = anchor_numbers(payload)?;
    let kind = payload.get("kind").and_then(Value::as_str).unwrap_or("display");
    let mut out: Map<String, Value> = Map::new();
    out.insert("anchor_kind".into(), json!(anchor_kind));
    out.insert("equation_kind".into(), json!(kind));
    if let Some(map) = numbers.as_object() {
        for (key, value) in map {
            out.insert(key.clone(), value.clone());
        }
    }
    let eq_id = payload.get("id").and_then(Value::as_str)
        .ok_or_else(|| "payload has no id".to_string())?;
    if anchor_kind == WORD_INLINE_OLE || anchor_kind == WORD_INLINE_DRAWING {
        if kind != "inline" {
            return Err("inline anchor profile used for a display equation".to_string());
        }
        out.insert("tag".into(), json!(tag_for(eq_id)?));
        out.insert("bookmark".into(), json!(bookmark_for(eq_id, false)?));
    } else if anchor_kind == WORD_DISPLAY {
        out.insert("position_half_points".into(), json!(0));
        out.insert("tag".into(), json!(tag_for(eq_id)?));
        out.insert("bookmark".into(), json!(bookmark_for(eq_id, false)?));
        let numbering = payload.get("numbering").and_then(Value::as_object);
        let numbered = numbering.map(|n| {
            n.get("enabled").and_then(Value::as_bool).unwrap_or(false)
                || n.get("template").map(|v| !v.is_null()).unwrap_or(false)
        }).unwrap_or(false);
        if numbered {
            let numbering = numbering.unwrap();
            let number_bookmark = numbering.get("bookmark").and_then(Value::as_str)
                .map(|s| s.to_string())
                .unwrap_or(bookmark_for(eq_id, true)?);
            let (centre, right) = tab_positions(
                content_width_twips.unwrap_or_else(|| text_width_twips(None, None, None)));
            out.insert("number_bookmark".into(), json!(number_bookmark));
            out.insert("tab_center_twips".into(), json!(centre));
            out.insert("tab_right_twips".into(), json!(right));
            let seq_name = numbering.get("seq_name").and_then(Value::as_str)
                .or_else(|| numbering.get("seq").and_then(Value::as_str))
                .unwrap_or("Equation");
            out.insert("seq_name".into(), json!(seq_name));
        }
    } else {
        out.insert("shape_name".into(), json!(shape_name(eq_id)?));
        out.insert("tag".into(), json!(tag_for(eq_id)?));
    }
    Ok(Value::Object(out))
}

pub fn same_anchor_value(have: Option<i64>, want: Option<i64>, tolerance: i64) -> bool {
    match (have, want) {
        (None, None) => true,
        (Some(a), Some(b)) => (a - b).abs() <= tolerance,
        _ => false,
    }
}
