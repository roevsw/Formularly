//! The canonical Formularly equation object: payload model, hashes and
//! validation.
//!
//! An equation object is a small JSON document.  The same bytes are stored in
//! the picture that Word and PowerPoint display (PNG text chunk, SVG
//! metadata), in the embedded OLE object and as a mirror in the package's
//! customXml store.  This module owns that document: how it is built from
//! editor data, how its four hashes are computed, which fields are required,
//! and how a stored copy is compared with a live one.

use std::collections::BTreeMap;
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::{json, Map, Value};

use crate::ast_schema::{ast_stats, validate_ast};
use crate::canonical::{
    ast_hash, canonical_json, canonicalise_numbers, format_hash, payload_hash, semantic_hash,
};
use crate::constants as C;
use crate::report::ValidationReport;

const KNOWN_TOP_LEVEL: &[&str] = &[
    "format",
    "version",
    "id",
    "rev",
    "kind",
    "source",
    "created",
    "updated",
    "ast",
    "latex",
    "style",
    "numbering",
    "render",
    "metadata",
    "assets",
    "extra",
    "hashes",
];

const HASH_KEYS: &[&str] = &["ast", "semantic", "format", "payload"];

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

/// `eq_` plus 60 bits of Crockford base32 entropy.
pub fn new_equation_id() -> String {
    use sha2::{Digest, Sha256};
    static COUNTER: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let mut out = String::from("eq_");
    let mut produced = 0usize;
    let mut round: u64 = 0;
    while produced < 12 {
        let mut hasher = Sha256::new();
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos() as u64).unwrap_or(0);
        let count = COUNTER.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let pid = std::process::id() as u64;
        hasher.update(nanos.to_le_bytes());
        hasher.update(count.to_le_bytes());
        hasher.update(pid.to_le_bytes());
        hasher.update(round.to_le_bytes());
        let digest = hasher.finalize();
        for byte in digest.iter() {
            if produced >= 12 {
                break;
            }
            let index = (byte & 0x1F) as usize;
            if index < C::ID_ALPHABET.len() && produced < 12 {
                out.push(C::ID_ALPHABET[index] as char);
                produced += 1;
            }
        }
        round += 1;
    }
    out
}

pub fn is_valid_id(value: &str) -> bool {
    C::is_valid_id(value)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Timestamp {
    pub seconds: i64,
    pub nanos: u32,
}

fn days_from_civil(year: i64, month: i64, day: i64) -> i64 {
    let y = if month <= 2 { year - 1 } else { year };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (month + 9) % 12;
    let doy = (153 * mp + 2) / 5 + day - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (y + if m <= 2 { 1 } else { 0 }, m, d)
}

fn days_in_month(year: i64, month: i64) -> i64 {
    match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            if (year % 4 == 0 && year % 100 != 0) || year % 400 == 0 {
                29
            } else {
                28
            }
        }
        _ => 0,
    }
}

fn parse_digits(bytes: &[u8], start: usize, len: usize) -> Option<i64> {
    if start + len > bytes.len() {
        return None;
    }
    let mut value: i64 = 0;
    for &b in &bytes[start..start + len] {
        if !b.is_ascii_digit() {
            return None;
        }
        value = value * 10 + (b - b'0') as i64;
    }
    Some(value)
}

/// Parse an ISO-8601 timestamp with an explicit offset into UTC.
pub fn parse_timestamp(value: &str) -> Option<Timestamp> {
    if value.is_empty() {
        return None;
    }
    let bytes = value.as_bytes();
    let year = parse_digits(bytes, 0, 4)?;
    if bytes.get(4) != Some(&b'-') {
        return None;
    }
    let month = parse_digits(bytes, 5, 2)?;
    if bytes.get(7) != Some(&b'-') {
        return None;
    }
    let day = parse_digits(bytes, 8, 2)?;
    let sep = *bytes.get(10)?;
    if sep != b'T' && sep != b't' && sep != b' ' {
        return None;
    }
    if sep == b' ' {
        // A space separator is accepted only when an explicit offset follows;
        // plain local times are rejected below because they carry no zone.
    }
    let hour = parse_digits(bytes, 11, 2)?;
    if bytes.get(13) != Some(&b':') {
        return None;
    }
    let minute = parse_digits(bytes, 14, 2)?;
    if bytes.get(16) != Some(&b':') {
        return None;
    }
    let second = parse_digits(bytes, 17, 2)?;
    if month < 1 || month > 12 || day < 1 || day > days_in_month(year, month)
        || hour > 23 || minute > 59 || second > 60
    {
        return None;
    }
    let mut pos = 19;
    let mut nanos: u32 = 0;
    if bytes.get(pos) == Some(&b'.') {
        pos += 1;
        let start = pos;
        while pos < bytes.len() && bytes[pos].is_ascii_digit() {
            pos += 1;
        }
        if pos == start {
            return None;
        }
        let frac = &value[start..pos];
        let mut digits = frac.chars().take(9).collect::<String>();
        while digits.len() < 9 {
            digits.push('0');
        }
        nanos = digits.parse::<u32>().ok()?;
    }
    let offset_seconds: i64 = match bytes.get(pos) {
        Some(b'Z') | Some(b'z') => {
            pos += 1;
            0
        }
        Some(b'+') | Some(b'-') => {
            let sign = if bytes[pos] == b'-' { -1 } else { 1 };
            pos += 1;
            let oh = parse_digits(bytes, pos, 2)?;
            pos += 2;
            if bytes.get(pos) == Some(&b':') {
                pos += 1;
            }
            let om = parse_digits(bytes, pos, 2)?;
            pos += 2;
            if oh > 23 || om > 59 {
                return None;
            }
            sign * (oh * 3600 + om * 60)
        }
        _ => return None,
    };
    if pos != bytes.len() {
        return None;
    }
    let days = days_from_civil(year, month, day);
    let seconds = days * 86400 + hour * 3600 + minute * 60 + second - offset_seconds;
    Some(Timestamp { seconds, nanos })
}

/// Current UTC time as `YYYY-MM-DDTHH:MM:SSZ`.
pub fn utcnow() -> String {
    let duration = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let total = duration.as_secs() as i64;
    let days = total.div_euclid(86400);
    let rem = total.rem_euclid(86400);
    let (year, month, day) = civil_from_days(days);
    let hour = rem / 3600;
    let minute = (rem % 3600) / 60;
    let second = rem % 60;
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z", year, month, day, hour, minute, second)
}

/// Round half away from zero for non-negative values (matches Office).
pub fn round_half_up(value: f64) -> i64 {
    if value >= 0.0 {
        (value + 0.5).floor() as i64
    } else {
        -((-value + 0.5).floor() as i64)
    }
}

fn round4(value: f64) -> f64 {
    format!("{:.4}", value).parse::<f64>().unwrap_or(value)
}

fn is_number(value: &Value) -> Option<f64> {
    match value {
        Value::Number(number) => number.as_f64(),
        _ => None,
    }
}

fn is_hex64(value: Option<&Value>) -> bool {
    match value {
        Some(Value::String(text)) => {
            text.len() == 64 && text.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        }
        _ => false,
    }
}

fn object_of(value: Option<&Value>) -> Map<String, Value> {
    match value {
        Some(Value::Object(map)) => map.clone(),
        _ => Map::new(),
    }
}

// ---------------------------------------------------------------------------
// Render metrics
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct RenderOptions<'a> {
    pub font_size_pt: f64,
    pub dpi: i64,
    pub color: &'a str,
    pub media: Option<Value>,
}

impl Default for RenderOptions<'_> {
    fn default() -> Self {
        RenderOptions { font_size_pt: 12.0, dpi: 600, color: "#000000", media: None }
    }
}

/// Build the `render` record from point measurements.
///
/// `depth_pt` is the distance from the maths baseline down to the bottom of
/// the picture; it is what inline anchors use to lower the run.  Every other
/// number in the record is derived from the three point measurements so a
/// writer never has to round by hand.
pub fn derive_render(width_pt: f64, height_pt: f64, depth_pt: f64,
                     options: &RenderOptions<'_>) -> Value {
    let width_pt = round4(width_pt);
    let height_pt = round4(height_pt);
    let depth_pt = round4(depth_pt);
    let dpi = options.dpi;
    let num = |value: f64| -> Value {
        if value.fract() == 0.0 && value.abs() < 9.0e15 {
            json!(value as i64)
        } else {
            json!(value)
        }
    };
    let mut out = Map::new();
    let mut insert = |key: &str, value: Value| {
        out.insert(key.to_string(), value);
    };
    insert("font_size_pt", num(round4(options.font_size_pt)));
    insert("width_pt", num(width_pt));
    insert("height_pt", num(height_pt));
    insert("depth_pt", num(depth_pt));
    insert("width_twips", json!(round_half_up(width_pt * C::TWIPS_PER_PT as f64)));
    insert("height_twips", json!(round_half_up(height_pt * C::TWIPS_PER_PT as f64)));
    insert("depth_twips", json!(round_half_up(depth_pt * C::TWIPS_PER_PT as f64)));
    insert("width_emu", json!(round_half_up(width_pt * C::EMU_PER_PT as f64)));
    insert("height_emu", json!(round_half_up(height_pt * C::EMU_PER_PT as f64)));
    insert("depth_emu", json!(round_half_up(depth_pt * C::EMU_PER_PT as f64)));
    insert("baseline_half_points",
           json!(-round_half_up(depth_pt * C::HALF_POINTS_PER_PT as f64)));
    insert("dpi", json!(dpi));
    insert("pixel_width", json!(std::cmp::max(1, round_half_up(width_pt / 72.0 * dpi as f64))));
    insert("pixel_height", json!(std::cmp::max(1, round_half_up(height_pt / 72.0 * dpi as f64))));
    insert("color", json!(options.color));
    if let Some(media) = &options.media {
        insert("media", media.clone());
    }
    Value::Object(out)
}

/// The integer anchor values implied by `render` (empty if points missing).
pub fn render_derivations(render: &Value) -> Map<String, Value> {
    let mut out = Map::new();
    let Some(map) = render.as_object() else { return out };
    let Some(width_pt) = map.get("width_pt").and_then(is_number) else { return out };
    let Some(height_pt) = map.get("height_pt").and_then(is_number) else { return out };
    let Some(depth_pt) = map.get("depth_pt").and_then(is_number) else { return out };
    let dpi = map.get("dpi").and_then(|v| v.as_i64()).filter(|v| *v != 0).unwrap_or(600);
    out.insert("width_twips".into(), json!(round_half_up(width_pt * C::TWIPS_PER_PT as f64)));
    out.insert("height_twips".into(), json!(round_half_up(height_pt * C::TWIPS_PER_PT as f64)));
    out.insert("depth_twips".into(), json!(round_half_up(depth_pt * C::TWIPS_PER_PT as f64)));
    out.insert("width_emu".into(), json!(round_half_up(width_pt * C::EMU_PER_PT as f64)));
    out.insert("height_emu".into(), json!(round_half_up(height_pt * C::EMU_PER_PT as f64)));
    out.insert("depth_emu".into(), json!(round_half_up(depth_pt * C::EMU_PER_PT as f64)));
    out.insert("baseline_half_points".into(),
               json!(-round_half_up(depth_pt * C::HALF_POINTS_PER_PT as f64)));
    out.insert("pixel_width".into(),
               json!(std::cmp::max(1, round_half_up(width_pt / 72.0 * dpi as f64))));
    out.insert("pixel_height".into(),
               json!(std::cmp::max(1, round_half_up(height_pt / 72.0 * dpi as f64))));
    out
}

/// Return a copy of `render` with every derived integer recomputed.
pub fn normalise_render(render: &Value) -> Value {
    let mut out = match render {
        Value::Object(map) => map.clone(),
        other => return other.clone(),
    };
    for (key, value) in render_derivations(render) {
        out.insert(key, value);
    }
    Value::Object(out)
}

#[derive(Debug, Clone, Default)]
pub struct ValidationContext {
    pub host: Option<String>,
    pub carrier_part: Option<String>,
    pub media_parts: Option<Vec<String>>,
}

pub fn validate_render(render: Option<&Value>, rep: &mut ValidationReport, strict: bool,
                       eq_id: Option<&str>, context: Option<&ValidationContext>) {
    let path = "render";
    let Some(render) = render else {
        if strict {
            rep.error("render.missing", "the payload has no rendered size record", path);
        } else {
            rep.warn("render.missing", "the payload has no rendered size record", path);
        }
        return;
    };
    let Some(map) = render.as_object() else {
        rep.error("render.not_object", "render must be an object", path);
        return;
    };
    let mut base_ok = true;
    for key in ["width_pt", "height_pt", "depth_pt", "font_size_pt"] {
        match map.get(key) {
            None | Some(Value::Null) => {
                rep.error("render.field_missing", format!("render.{key} is required"),
                          &format!("{path}.{key}"));
                base_ok = false;
            }
            Some(value) => {
                let ok = is_number(value).map(|v| v.is_finite()).unwrap_or(false);
                if !ok {
                    rep.error("render.field_invalid",
                              format!("render.{key} must be a finite number"),
                              &format!("{path}.{key}"));
                    base_ok = false;
                }
            }
        }
    }
    if !base_ok {
        return;
    }
    let width_pt = is_number(&map["width_pt"]).unwrap();
    let height_pt = is_number(&map["height_pt"]).unwrap();
    let depth_pt = is_number(&map["depth_pt"]).unwrap();
    let font_size = is_number(&map["font_size_pt"]).unwrap();
    if width_pt <= 0.0 {
        rep.error("render.width_nonpositive", "width_pt must be greater than zero",
                  &format!("{path}.width_pt"));
    }
    if height_pt <= 0.0 {
        rep.error("render.height_nonpositive", "height_pt must be greater than zero",
                  &format!("{path}.height_pt"));
    }
    if depth_pt < 0.0 {
        rep.error("render.depth_negative", "depth_pt must not be negative",
                  &format!("{path}.depth_pt"));
    }
    if depth_pt > height_pt + 1e-6 {
        rep.error("render.depth_exceeds_height", "depth_pt cannot exceed height_pt",
                  &format!("{path}.depth_pt"));
    }
    if font_size <= 0.0 {
        rep.error("render.font_size_nonpositive", "font_size_pt must be greater than zero",
                  &format!("{path}.font_size_pt"));
    }

    match map.get("dpi") {
        None => {}
        Some(value) => {
            let valid = value.as_i64().map(|v| v > 0).unwrap_or(false);
            if !valid {
                rep.error("render.dpi_invalid", "dpi must be a positive integer",
                          &format!("{path}.dpi"));
            }
        }
    }

    for (key, want) in render_derivations(render) {
        let Some(have) = map.get(&key) else {
            let code = "render.derived_missing";
            let message = format!("render.{key} is missing");
            let kpath = format!("{path}.{key}");
            if strict {
                rep.error(code, message, &kpath);
            } else {
                rep.warn(code, message, &kpath);
            }
            continue;
        };
        let Some(have_int) = have.as_i64() else {
            rep.error("render.derived_type", format!("render.{key} must be an integer"),
                      &format!("{path}.{key}"));
            continue;
        };
        let want_int = want.as_i64().unwrap_or(0);
        if have_int != want_int {
            rep.error("render.derived_mismatch",
                      format!("render.{key} is {have_int}, expected {want_int} from the point measurements"),
                      &format!("{path}.{key}"));
        }
    }

    if let Some(color) = map.get("color") {
        if !color.is_null() {
            let ok = color.as_str().map(|s| !s.is_empty()).unwrap_or(false);
            if !ok {
                rep.error("render.color_invalid", "render.color must be a non-empty string",
                          &format!("{path}.color"));
            }
        }
    }

    if let Some(media) = map.get("media") {
        if !media.is_null() {
            let Some(media_map) = media.as_object() else {
                rep.error("render.media_invalid", "render.media must be an object",
                          &format!("{path}.media"));
                return;
            };
            for (key, part) in media_map {
                let mpath = format!("{path}.media.{key}");
                if !matches!(key.as_str(), "png" | "svg" | "emf") {
                    rep.warn("render.media_unknown_kind",
                             format!("unknown media kind {key:?}"), &mpath);
                    continue;
                }
                let Some(part_str) = part.as_str().filter(|s| !s.is_empty()) else {
                    rep.error("render.media_part_invalid", "media part must be a part name", &mpath);
                    continue;
                };
                let mut allowed: Vec<String> = Vec::new();
                if let Some(id) = eq_id {
                    if C::is_valid_id(id) {
                        if let Ok(name) = C::media_part_name("word", id, key) {
                            allowed.push(name);
                        }
                        if let Ok(name) = C::media_part_name("powerpoint", id, key) {
                            allowed.push(name);
                        }
                    }
                }
                if !allowed.iter().any(|a| a == part_str) {
                    rep.error("render.media_part_name",
                              format!("media part {part_str:?} is not a canonical eqe_<id>.{key} name"),
                              &mpath);
                }
            }
            if let Some(ctx) = context {
                if let Some(media_parts) = &ctx.media_parts {
                    for (key, part) in media_map {
                        if let Some(part_str) = part.as_str() {
                            if !media_parts.iter().any(|p| p == part_str) {
                                rep.warn("render.media_part_missing",
                                         format!("declared media part {part_str:?} is not in the package"),
                                         &format!("{path}.media.{key}"));
                            }
                        }
                    }
                }
                if let Some(carrier) = &ctx.carrier_part {
                    if carrier.starts_with("word/media/") || carrier.starts_with("ppt/media/") {
                        let found = media_map.values().any(|v| v.as_str() == Some(carrier.as_str()));
                        if !found {
                            rep.warn("render.media_undeclared",
                                     format!("payload is carried by {carrier:?} but that part is not listed in render.media"),
                                     &format!("{path}.media"));
                        }
                    }
                }
                if let Some(host) = &ctx.host {
                    if host == "word" || host == "powerpoint" {
                        let prefix = if host == "word" { "word/" } else { "ppt/" };
                        for (key, part) in media_map {
                            if let Some(part_str) = part.as_str() {
                                if (part_str.starts_with("word/") || part_str.starts_with("ppt/"))
                                    && !part_str.starts_with(prefix)
                                {
                                    rep.warn("render.media_host_stale",
                                             format!("media part {part_str:?} names a different host prefix"),
                                             &format!("{path}.media.{key}"));
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Record validation pieces
// ---------------------------------------------------------------------------

pub fn validate_numbering(numbering: Option<&Value>, rep: &mut ValidationReport, path: &str) {
    let Some(numbering) = numbering else { return };
    if numbering.is_null() {
        return;
    }
    let Some(map) = numbering.as_object() else {
        rep.error("numbering.not_object", "numbering must be an object or null", path);
        return;
    };
    if let Some(enabled) = map.get("enabled") {
        if !enabled.is_boolean() {
            rep.error("numbering.enabled", "enabled must be a boolean",
                      &format!("{path}.enabled"));
        }
    }
    let seq = if map.contains_key("seq_name") { map.get("seq_name") } else { map.get("seq") };
    if let Some(seq) = seq {
        if !seq.is_null() {
            let valid = seq.as_str().map(|s| {
                let mut chars = s.chars();
                match chars.next() {
                    Some(first) if first.is_alphabetic() => {
                        s.chars().count() <= 40
                            && chars.all(|c| c.is_alphanumeric() || c == '_')
                    }
                    _ => false,
                }
            }).unwrap_or(false);
            if !valid {
                rep.error("numbering.seq_name",
                          "seq_name must be a Word field name (letters, digits, underscore)",
                          &format!("{path}.seq_name"));
            }
        }
    }
    if let Some(template) = map.get("template") {
        if !template.is_null() {
            let text = template.as_str();
            match text {
                Some(text) if text.contains("{n}") || text.contains("{counter}") => {
                    if text.matches("{n}").count() > 1 {
                        rep.error("numbering.template_repeat",
                                  "template may contain {n} only once",
                                  &format!("{path}.template"));
                    }
                }
                _ => {
                    rep.error("numbering.template", "template must contain {n} or {counter}",
                              &format!("{path}.template"));
                }
            }
        }
    }
    if let Some(bookmark) = map.get("bookmark") {
        if !bookmark.is_null() {
            let valid = bookmark.as_str().map(|s| {
                s.starts_with(C::NUMBER_BOOKMARK_PREFIX) && s.chars().count() <= C::MAX_BOOKMARK_LENGTH
            }).unwrap_or(false);
            if !valid {
                rep.error("numbering.bookmark",
                          "bookmark must start with meqnum_ and fit in 40 characters",
                          &format!("{path}.bookmark"));
            }
        }
    }
    if let Some(value) = map.get("value") {
        if !value.is_null() {
            let valid = value.as_i64().map(|v| v >= 1).unwrap_or(false);
            if !valid {
                rep.error("numbering.value", "value must be a positive integer",
                          &format!("{path}.value"));
            }
        }
    }
    for key in ["chapter_sep", "chapter_style"] {
        if let Some(value) = map.get(key) {
            if !value.is_null() && !value.is_string() {
                rep.error(&format!("numbering.{key}"), format!("{key} must be a string"),
                          &format!("{path}.{key}"));
            }
        }
    }
}

pub fn validate_metadata(metadata: Option<&Value>, rep: &mut ValidationReport, path: &str) {
    let Some(metadata) = metadata else { return };
    if metadata.is_null() {
        return;
    }
    let Some(map) = metadata.as_object() else {
        rep.error("metadata.not_object", "metadata must be an object", path);
        return;
    };
    for (key, value) in map {
        if value.is_null() {
            continue;
        }
        if value.is_object() || value.is_array() {
            if let Err(exc) = canonical_json(value) {
                rep.error("metadata.value", exc.to_string(), &format!("{path}.{key}"));
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Payload validation
// ---------------------------------------------------------------------------

pub fn validate_payload(payload: &Value, strict: bool,
                        context: Option<&ValidationContext>) -> ValidationReport {
    let mut rep = ValidationReport::new();
    let Some(map) = payload.as_object() else {
        rep.error("payload.not_object", "payload must be a JSON object", "");
        return rep;
    };

    if map.get("format").and_then(Value::as_str) != Some(C::PAYLOAD_FORMAT) {
        rep.error("payload.format",
                  format!("payload format must be \"{}\"", C::PAYLOAD_FORMAT), "format");
    }
    let version_ok = crate::payload::has_current_version(payload);
    if !version_ok {
        rep.error("payload.version", format!("payload version must be {}", C::PAYLOAD_VERSION),
                  "version");
    }

    let eq_id = match map.get("id").and_then(Value::as_str) {
        Some(id) if C::is_valid_id(id) => Some(id.to_string()),
        _ => {
            rep.error("payload.id",
                      "id must match eq_ followed by 12 Crockford base32 characters", "id");
            None
        }
    };

    let rev_ok = map.get("rev").and_then(Value::as_i64).map(|v| v >= 1).unwrap_or(false);
    if !rev_ok {
        rep.error("payload.rev", "rev must be a positive integer", "rev");
    }

    if !matches!(map.get("kind").and_then(Value::as_str), Some(k) if C::KINDS.contains(&k)) {
        rep.error("payload.kind", "kind must be \"inline\" or \"display\"", "kind");
    }

    if !matches!(map.get("source").and_then(Value::as_str), Some(s) if C::SOURCES.contains(&s)) {
        rep.error("payload.source", format!("source must be one of {}", C::SOURCES.join(", ")),
                  "source");
    }

    let created = map.get("created").and_then(Value::as_str).and_then(parse_timestamp);
    let updated = map.get("updated").and_then(Value::as_str).and_then(parse_timestamp);
    if created.is_none() {
        rep.error("payload.created", "created must be an ISO-8601 UTC timestamp", "created");
    }
    if updated.is_none() {
        rep.error("payload.updated", "updated must be an ISO-8601 UTC timestamp", "updated");
    }
    if let (Some(created), Some(updated)) = (created, updated) {
        if updated < created {
            rep.error("payload.updated_before_created", "updated is earlier than created", "updated");
        }
    }

    let ast = map.get("ast").cloned().unwrap_or(Value::Null);
    let ast_rep = validate_ast(&ast, strict);
    rep.extend(&ast_rep);
    if let (Some(ast_map), Some(kind)) = (ast.as_object(), map.get("kind").and_then(Value::as_str)) {
        if let Some(ast_style) = ast_map.get("style").and_then(Value::as_str) {
            if C::KINDS.contains(&ast_style) && ast_style != kind {
                rep.warn("payload.kind_style_mismatch",
                         format!("kind is {kind:?} but ast.style is {ast_style:?}"), "ast.style");
            }
        }
    }

    if let Some(latex) = map.get("latex") {
        if !latex.is_null() && !latex.is_string() {
            rep.error("payload.latex", "latex must be a string or null", "latex");
        }
    }
    if let Some(style) = map.get("style") {
        if !style.is_null() && !style.is_object() {
            rep.error("payload.style", "style must be an object", "style");
        }
    }
    validate_numbering(map.get("numbering"), &mut rep, "numbering");
    validate_metadata(map.get("metadata"), &mut rep, "metadata");

    for key in ["assets", "extra"] {
        if let Some(value) = map.get(key) {
            if !value.is_null() && !value.is_object() {
                rep.error(&format!("payload.{key}"), format!("{key} must be an object"), key);
            }
        }
    }

    let render = map.get("render");
    validate_render(render, &mut rep, strict, eq_id.as_deref(), context);

    match map.get("hashes") {
        Some(Value::Object(hashes)) => {
            for key in HASH_KEYS {
                match hashes.get(*key) {
                    None | Some(Value::Null) => {
                        let code = "payload.hash_missing";
                        let message = format!("hashes.{key} is missing");
                        let path = format!("hashes.{key}");
                        if strict {
                            rep.error(code, message, &path);
                        } else {
                            rep.warn(code, message, &path);
                        }
                    }
                    Some(value) if !is_hex64(Some(value)) => {
                        rep.error("payload.hash_invalid",
                                  format!("hashes.{key} must be 64 lowercase hex digits"),
                                  &format!("hashes.{key}"));
                    }
                    _ => {}
                }
            }
            let stored_ast = hashes.get("ast").and_then(Value::as_str).unwrap_or("");
            let stored_sem = hashes.get("semantic").and_then(Value::as_str).unwrap_or("");
            let stored_fmt = hashes.get("format").and_then(Value::as_str).unwrap_or("");
            let stored_payload = hashes.get("payload").and_then(Value::as_str).unwrap_or("");
            if is_hex64(hashes.get("ast")) {
                match ast_hash(&ast) {
                    Ok(actual) if actual != stored_ast => {
                        rep.error("hash.ast_mismatch", "stored ast hash does not match the AST",
                                  "hashes.ast");
                    }
                    Err(exc) => {
                        rep.error("payload.serialisation",
                                  format!("payload cannot be serialised: {exc}"), "");
                    }
                    _ => {}
                }
            }
            if is_hex64(hashes.get("semantic")) {
                match semantic_hash(&ast) {
                    Ok(actual) if actual != stored_sem => {
                        rep.error("hash.semantic_mismatch",
                                  "stored semantic hash does not match the AST", "hashes.semantic");
                    }
                    Err(exc) => {
                        rep.error("payload.serialisation",
                                  format!("payload cannot be serialised: {exc}"), "");
                    }
                    _ => {}
                }
            }
            if is_hex64(hashes.get("format")) {
                match format_hash(&ast, map.get("style"), map.get("render")) {
                    Ok(actual) if actual != stored_fmt => {
                        rep.error("hash.format_mismatch",
                                  "stored format hash does not match the presentation",
                                  "hashes.format");
                    }
                    Err(exc) => {
                        rep.error("payload.serialisation",
                                  format!("payload cannot be serialised: {exc}"), "");
                    }
                    _ => {}
                }
            }
            if is_hex64(hashes.get("payload")) {
                match payload_hash(payload) {
                    Ok(actual) if actual != stored_payload => {
                        rep.error("hash.payload_mismatch",
                                  "stored payload hash does not match the payload contents",
                                  "hashes.payload");
                    }
                    Err(exc) => {
                        rep.error("payload.serialisation",
                                  format!("payload cannot be serialised: {exc}"), "");
                    }
                    _ => {}
                }
            }
        }
        _ => {
            if strict {
                rep.error("payload.hashes_missing", "payload has no hashes object", "hashes");
            } else {
                rep.warn("payload.hashes_missing", "payload has no hashes object", "hashes");
            }
        }
    }

    let mut unknown: Vec<&String> = map.keys().filter(|k| !KNOWN_TOP_LEVEL.contains(&k.as_str())).collect();
    unknown.sort();
    for key in unknown {
        rep.warn("payload.unknown_field",
                 format!("unrecognised top-level field {key:?} is preserved on read"), key);
    }

    match canonical_json(payload) {
        Ok(text) => {
            if text.len() > C::MAX_PAYLOAD_BYTES {
                rep.error("payload.too_large",
                          format!("canonical payload is {} bytes; limit is {}",
                                  text.len(), C::MAX_PAYLOAD_BYTES), "");
            }
        }
        Err(exc) => {
            rep.error("payload.serialisation", format!("payload cannot be serialised: {exc}"), "");
        }
    }
    rep
}

// ---------------------------------------------------------------------------
// The object
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Default)]
pub struct BuildOptions {
    pub id: Option<String>,
    pub rev: Option<i64>,
    pub kind: Option<String>,
    pub source: Option<String>,
    pub latex: Option<Value>,
    pub style: Option<Value>,
    pub numbering: Option<Value>,
    pub render: Option<Value>,
    pub metadata: Option<Value>,
    pub assets: Option<Value>,
    pub extra: Option<Value>,
    pub created: Option<String>,
    pub updated: Option<String>,
    pub strict: Option<bool>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct EquationObject {
    pub id: String,
    pub rev: i64,
    pub kind: String,
    pub source: String,
    pub ast: Value,
    pub latex: Option<Value>,
    pub style: Map<String, Value>,
    pub numbering: Option<Value>,
    pub render: Map<String, Value>,
    pub metadata: Map<String, Value>,
    pub created: String,
    pub updated: String,
    pub assets: Map<String, Value>,
    pub extra: Map<String, Value>,
    pub hashes: BTreeMap<String, String>,
    pub unknown: Map<String, Value>,
}

impl Default for EquationObject {
    fn default() -> Self {
        EquationObject {
            id: new_equation_id(),
            rev: 1,
            kind: "display".to_string(),
            source: "editor".to_string(),
            ast: json!({}),
            latex: None,
            style: Map::new(),
            numbering: None,
            render: Map::new(),
            metadata: Map::new(),
            created: utcnow(),
            updated: utcnow(),
            assets: Map::new(),
            extra: Map::new(),
            hashes: BTreeMap::new(),
            unknown: Map::new(),
        }
    }
}

impl EquationObject {
    pub fn build(ast: Value, options: BuildOptions) -> Result<EquationObject, String> {
        let ast = canonicalise_numbers(&ast);
        let kind = options.kind.or_else(|| {
            ast.get("style").and_then(Value::as_str)
                .filter(|s| C::KINDS.contains(s)).map(|s| s.to_string())
        }).unwrap_or_else(|| "display".to_string());
        let now = utcnow();
        let created = options.created.unwrap_or_else(|| now.clone());
        let updated = options.updated.unwrap_or(now);
        let strict = options.strict.unwrap_or(true);
        let render = match &options.render {
            Some(value) if value.as_object().map(|m| !m.is_empty()).unwrap_or(false) => {
                let normalised = normalise_render(value);
                normalised.as_object().cloned().unwrap_or_default()
            }
            _ => Map::new(),
        };
        let obj = EquationObject {
            id: options.id.unwrap_or_else(new_equation_id),
            rev: options.rev.unwrap_or(1),
            kind,
            source: options.source.unwrap_or_else(|| "editor".to_string()),
            ast,
            latex: options.latex.filter(|v| !v.is_null()),
            style: object_of(options.style.as_ref()),
            numbering: options.numbering.filter(|v| !v.is_null()),
            render,
            metadata: object_of(options.metadata.as_ref()),
            created,
            updated,
            assets: object_of(options.assets.as_ref()),
            extra: object_of(options.extra.as_ref()),
            hashes: BTreeMap::new(),
            unknown: Map::new(),
        };
        let rep = validate_ast(&obj.ast, strict);
        rep.raise_for_errors()?;
        let mut obj = obj;
        obj.stamp()?;
        Ok(obj)
    }

    pub fn from_payload(payload: &Value) -> Result<EquationObject, String> {
        let canonical = canonicalise_numbers(payload);
        let Some(map) = canonical.as_object() else {
            return Err("payload must be an object".to_string());
        };
        let mut unknown = Map::new();
        for (key, value) in map {
            if !KNOWN_TOP_LEVEL.contains(&key.as_str()) {
                unknown.insert(key.clone(), value.clone());
            }
        }
        let rev = match map.get("rev") {
            Some(Value::Number(n)) => n.as_i64().unwrap_or(1),
            Some(Value::String(s)) => s.parse::<i64>().unwrap_or(1),
            _ => 1,
        };
        let rev = if rev == 0 { 1 } else { rev };
        Ok(EquationObject {
            id: map.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
            rev,
            kind: map.get("kind").and_then(Value::as_str).unwrap_or("display").to_string(),
            source: map.get("source").and_then(Value::as_str).unwrap_or("editor").to_string(),
            ast: map.get("ast").cloned().unwrap_or_else(|| json!({})),
            latex: map.get("latex").filter(|v| !v.is_null()).cloned(),
            style: object_of(map.get("style")),
            numbering: map.get("numbering").filter(|v| !v.is_null()).cloned(),
            render: object_of(map.get("render")),
            metadata: object_of(map.get("metadata")),
            created: map.get("created").and_then(Value::as_str).unwrap_or("").to_string(),
            updated: map.get("updated").and_then(Value::as_str).unwrap_or("").to_string(),
            assets: object_of(map.get("assets")),
            extra: object_of(map.get("extra")),
            hashes: match map.get("hashes") {
                Some(Value::Object(h)) => h.iter()
                    .filter_map(|(k, v)| v.as_str().map(|s| (k.clone(), s.to_string())))
                    .collect(),
                _ => BTreeMap::new(),
            },
            unknown,
        })
    }

    pub fn to_payload(&self) -> Value {
        let mut payload = Map::new();
        payload.insert("format".into(), json!(C::PAYLOAD_FORMAT));
        payload.insert("version".into(), json!(C::PAYLOAD_VERSION));
        payload.insert("id".into(), json!(self.id));
        payload.insert("rev".into(), json!(self.rev));
        payload.insert("kind".into(), json!(self.kind));
        payload.insert("source".into(), json!(self.source));
        payload.insert("created".into(), json!(self.created));
        payload.insert("updated".into(), json!(self.updated));
        payload.insert("ast".into(), self.ast.clone());
        if let Some(latex) = &self.latex {
            payload.insert("latex".into(), latex.clone());
        }
        if !self.style.is_empty() {
            payload.insert("style".into(), Value::Object(self.style.clone()));
        }
        if let Some(numbering) = &self.numbering {
            payload.insert("numbering".into(), numbering.clone());
        }
        if !self.render.is_empty() {
            payload.insert("render".into(), Value::Object(self.render.clone()));
        }
        if !self.metadata.is_empty() {
            payload.insert("metadata".into(), Value::Object(self.metadata.clone()));
        }
        if !self.hashes.is_empty() {
            let mut hashes = Map::new();
            for key in HASH_KEYS {
                if let Some(value) = self.hashes.get(*key) {
                    hashes.insert((*key).to_string(), json!(value));
                }
            }
            for (key, value) in &self.hashes {
                if !hashes.contains_key(key) {
                    hashes.insert(key.clone(), json!(value));
                }
            }
            payload.insert("hashes".into(), Value::Object(hashes));
        }
        if !self.assets.is_empty() {
            payload.insert("assets".into(), Value::Object(self.assets.clone()));
        }
        if !self.extra.is_empty() {
            payload.insert("extra".into(), Value::Object(self.extra.clone()));
        }
        for (key, value) in &self.unknown {
            if !payload.contains_key(key) {
                payload.insert(key.clone(), value.clone());
            }
        }
        Value::Object(payload)
    }

    pub fn to_json(&self) -> Result<String, String> {
        canonical_json(&self.to_payload()).map_err(|e| e.to_string())
    }

    pub fn to_bytes(&self) -> Result<Vec<u8>, String> {
        Ok(self.to_json()?.into_bytes())
    }

    pub fn compute_hashes(&self) -> Result<BTreeMap<String, String>, String> {
        let payload = self.to_payload();
        let map = payload.as_object().expect("payload is an object");
        let ast = map.get("ast").cloned().unwrap_or(Value::Null);
        let mut out = BTreeMap::new();
        out.insert("ast".into(), ast_hash(&ast).map_err(|e| e.to_string())?);
        out.insert("semantic".into(), semantic_hash(&ast).map_err(|e| e.to_string())?);
        out.insert("format".into(),
                   format_hash(&ast, map.get("style"), map.get("render"))
                       .map_err(|e| e.to_string())?);
        out.insert("payload".into(), payload_hash(&payload).map_err(|e| e.to_string())?);
        Ok(out)
    }

    pub fn stamp(&mut self) -> Result<(), String> {
        if !self.render.is_empty() {
            let normalised = normalise_render(&Value::Object(self.render.clone()));
            self.render = normalised.as_object().cloned().unwrap_or_default();
        }
        let payload = self.to_payload();
        let map = payload.as_object().expect("payload is an object");
        let ast = map.get("ast").cloned().unwrap_or(Value::Null);
        let mut hashes: BTreeMap<String, String> = BTreeMap::new();
        hashes.insert("ast".into(), ast_hash(&ast).map_err(|e| e.to_string())?);
        hashes.insert("semantic".into(), semantic_hash(&ast).map_err(|e| e.to_string())?);
        hashes.insert("format".into(),
                      format_hash(&ast, map.get("style"), map.get("render"))
                          .map_err(|e| e.to_string())?);
        let mut with_hashes = map.clone();
        let mut hash_obj = Map::new();
        for (k, v) in &hashes {
            hash_obj.insert(k.clone(), json!(v));
        }
        with_hashes.insert("hashes".into(), Value::Object(hash_obj));
        let payload_hash_value = payload_hash(&Value::Object(with_hashes)).map_err(|e| e.to_string())?;
        hashes.insert("payload".into(), payload_hash_value);
        self.hashes = hashes;
        Ok(())
    }

    pub fn bump(&mut self, source: Option<&str>, now: Option<&str>) -> Result<(), String> {
        self.rev += 1;
        self.updated = now.map(|s| s.to_string()).unwrap_or_else(utcnow);
        if let Some(source) = source {
            self.source = source.to_string();
        }
        self.stamp()
    }

    /// Return a copy with a fresh identity, as made by copy/paste.
    pub fn rekey(&self, host: Option<&str>, source: &str, now: Option<&str>)
                 -> Result<EquationObject, String> {
        let mut clone = EquationObject::from_payload(&self.to_payload())?;
        clone.id = new_equation_id();
        clone.rev = 1;
        clone.source = source.to_string();
        let stamp = now.map(|s| s.to_string()).unwrap_or_else(utcnow);
        clone.created = stamp.clone();
        clone.updated = stamp;
        if let Some(Value::Object(mut media)) = clone.render.get("media").cloned() {
            for ext in ["png", "svg", "emf"] {
                if media.contains_key(ext) {
                    if let Ok(name) = C::media_part_name(host.unwrap_or("word"), &clone.id, ext) {
                        media.insert(ext.to_string(), json!(name));
                    }
                }
            }
            clone.render.insert("media".to_string(), Value::Object(media));
        }
        clone.stamp()?;
        Ok(clone)
    }

    pub fn clone_object(&self) -> Result<EquationObject, String> {
        EquationObject::from_payload(&self.to_payload())
    }

    pub fn validate(&self, strict: bool, context: Option<&ValidationContext>) -> ValidationReport {
        validate_payload(&self.to_payload(), strict, context)
    }

    pub fn summary(&self) -> Value {
        let stats = ast_stats(&self.ast);
        let render = &self.render;
        json!({
            "id": self.id,
            "rev": self.rev,
            "kind": self.kind,
            "source": self.source,
            "latex": self.latex.clone().unwrap_or(Value::Null),
            "nodes": stats.nodes,
            "depth": stats.depth,
            "width_pt": render.get("width_pt").cloned().unwrap_or(Value::Null),
            "height_pt": render.get("height_pt").cloned().unwrap_or(Value::Null),
            "depth_pt": render.get("depth_pt").cloned().unwrap_or(Value::Null),
            "baseline_half_points": render.get("baseline_half_points").cloned().unwrap_or(Value::Null),
            "payload_hash": self.hashes.get("payload").cloned().map(Value::String).unwrap_or(Value::Null),
        })
    }
}

// ---------------------------------------------------------------------------
// Reconciliation
// ---------------------------------------------------------------------------

fn reconcile_result(state: &str, reason: &str) -> Map<String, Value> {
    let mut out = Map::new();
    out.insert("state".into(), json!(state));
    out.insert("reason".into(), json!(reason));
    out
}

/// Compare the stored payload with the copy found in the live document.
///
/// Presentation-only edits (colours, box fill, font size) are reported as
/// `format_only` and never as an external edit: Word and PowerPoint rewrite
/// run formatting on every save, which says nothing about the maths.  Only a
/// change to the semantic projection is an `external_edit`.
pub fn reconcile(stored: Option<&Value>, live: Option<&Value>) -> Value {
    if stored.is_none() && live.is_none() {
        return Value::Object(reconcile_result(C::RECONCILE_ERROR, "both payloads are missing"));
    }
    if stored.is_none() {
        let live = live.unwrap();
        let mut out = reconcile_result(C::RECONCILE_ORPHAN, "live object has no stored record");
        if let Some(map) = live.as_object() {
            if let Some(id) = map.get("id") {
                out.insert("id".into(), id.clone());
            }
            if let Some(rev) = map.get("rev") {
                out.insert("rev".into(), rev.clone());
            }
        }
        return Value::Object(out);
    }
    if live.is_none() {
        let stored = stored.unwrap();
        let mut out = reconcile_result(C::RECONCILE_MISSING, "stored record has no live object");
        if let Some(map) = stored.as_object() {
            if let Some(id) = map.get("id") {
                out.insert("id".into(), id.clone());
            }
            if let Some(rev) = map.get("rev") {
                out.insert("rev".into(), rev.clone());
            }
        }
        return Value::Object(out);
    }
    let stored = stored.unwrap();
    let live = live.unwrap();
    for (label, payload) in [("stored", stored), ("live", live)] {
        if !payload.is_object() {
            return Value::Object(reconcile_result(
                C::RECONCILE_ERROR, &format!("{label} payload is not an object")));
        }
    }
    let stored_map = stored.as_object().unwrap();
    let live_map = live.as_object().unwrap();
    let stored_hashes = stored_map.get("hashes").and_then(Value::as_object);
    let live_hashes = live_map.get("hashes").and_then(Value::as_object);
    let stored_hash = stored_hashes.and_then(|h| h.get("payload"));
    let live_hash = live_hashes.and_then(|h| h.get("payload"));
    if is_hex64(stored_hash) {
        match payload_hash(stored) {
            Ok(actual) => {
                if actual != stored_hash.and_then(Value::as_str).unwrap_or("") {
                    let mut out = reconcile_result(C::RECONCILE_CORRUPT,
                        "stored payload hash does not match its contents");
                    if let Some(v) = stored_map.get("id") { out.insert("id".into(), v.clone()); }
                    if let Some(v) = stored_map.get("rev") { out.insert("rev".into(), v.clone()); }
                    return Value::Object(out);
                }
            }
            Err(_) => {
                let mut out = reconcile_result(C::RECONCILE_CORRUPT,
                    "stored payload cannot be serialised");
                if let Some(v) = stored_map.get("id") { out.insert("id".into(), v.clone()); }
                if let Some(v) = stored_map.get("rev") { out.insert("rev".into(), v.clone()); }
                return Value::Object(out);
            }
        }
    }
    if is_hex64(live_hash) {
        match payload_hash(live) {
            Ok(actual) => {
                if actual != live_hash.and_then(Value::as_str).unwrap_or("") {
                    let mut out = reconcile_result(C::RECONCILE_CORRUPT,
                        "live payload hash does not match its contents");
                    if let Some(v) = live_map.get("id") { out.insert("id".into(), v.clone()); }
                    if let Some(v) = live_map.get("rev") { out.insert("rev".into(), v.clone()); }
                    return Value::Object(out);
                }
            }
            Err(_) => {
                let mut out = reconcile_result(C::RECONCILE_CORRUPT,
                    "live payload cannot be serialised");
                if let Some(v) = live_map.get("id") { out.insert("id".into(), v.clone()); }
                if let Some(v) = live_map.get("rev") { out.insert("rev".into(), v.clone()); }
                return Value::Object(out);
            }
        }
    }
    let stored_ast = stored_map.get("ast").cloned().unwrap_or_else(|| json!({}));
    let live_ast = live_map.get("ast").cloned().unwrap_or_else(|| json!({}));
    let stored_sem = semantic_hash(&stored_ast).unwrap_or_default();
    let live_sem = semantic_hash(&live_ast).unwrap_or_default();
    let stored_fmt = format_hash(&stored_ast, stored_map.get("style"), stored_map.get("render"))
        .unwrap_or_default();
    let live_fmt = format_hash(&live_ast, live_map.get("style"), live_map.get("render"))
        .unwrap_or_default();
    let mut out = Map::new();
    let base_id_rev = |out: &mut Map<String, Value>| {
        if let Some(v) = stored_map.get("id") { out.insert("id".into(), v.clone()); }
        if let Some(v) = stored_map.get("rev") { out.insert("rev".into(), v.clone()); }
    };
    if stored_sem != live_sem {
        out.insert("state".into(), json!(C::RECONCILE_EXTERNAL_EDIT));
        out.insert("reason".into(), json!("the mathematics changed"));
        base_id_rev(&mut out);
        if let Some(v) = live_map.get("rev") { out.insert("live_rev".into(), v.clone()); }
        out.insert("stored_semantic".into(), json!(stored_sem));
        out.insert("live_semantic".into(), json!(live_sem));
        return Value::Object(out);
    }
    if stored_fmt != live_fmt {
        out.insert("state".into(), json!(C::RECONCILE_FORMAT_ONLY));
        out.insert("reason".into(), json!("only presentation attributes changed"));
        base_id_rev(&mut out);
        out.insert("stored_format".into(), json!(stored_fmt));
        out.insert("live_format".into(), json!(live_fmt));
        return Value::Object(out);
    }
    let stored_payload_hash = payload_hash(stored).unwrap_or_default();
    let live_payload_hash = payload_hash(live).unwrap_or_default();
    if stored_payload_hash != live_payload_hash {
        out.insert("state".into(), json!(C::RECONCILE_IDENTICAL));
        out.insert("reason".into(),
                   json!("same mathematics; only metadata or geometry changed"));
        base_id_rev(&mut out);
        if let Some(v) = live_map.get("rev") { out.insert("live_rev".into(), v.clone()); }
        out.insert("payload_equal".into(), json!(false));
        return Value::Object(out);
    }
    out.insert("state".into(), json!(C::RECONCILE_IDENTICAL));
    out.insert("reason".into(), json!("payloads are byte-identical"));
    base_id_rev(&mut out);
    out.insert("payload_equal".into(), json!(true));
    Value::Object(out)
}

/// Apply an external edit: keep identity, take the live AST, bump revision.
pub fn adopt_live(stored: &Value, live: &Value, source: &str, now: Option<&str>)
                  -> Result<Value, String> {
    if !stored.is_object() || !live.is_object() {
        return Err("both payloads must be objects".to_string());
    }
    let mut obj = EquationObject::from_payload(stored)?;
    let live_map = live.as_object().unwrap();
    obj.ast = match live_map.get("ast") {
        Some(v) if v.as_object().map(|m| !m.is_empty()).unwrap_or(false) => v.clone(),
        _ => json!({}),
    };
    if live_map.contains_key("latex") {
        obj.latex = live_map.get("latex").filter(|v| !v.is_null()).cloned();
    }
    if live_map.contains_key("style") {
        obj.style = object_of(live_map.get("style"));
    }
    if live_map.contains_key("render") {
        let render = live_map.get("render").cloned().unwrap_or_else(|| json!({}));
        let normalised = normalise_render(&render);
        obj.render = normalised.as_object().cloned().unwrap_or_default();
    }
    obj.source = source.to_string();
    obj.bump(Some(source), now)?;
    Ok(obj.to_payload())
}

/// Fresh identity for a pasted copy, with media part names for `host`.
pub fn retarget_copy(payload: &Value, host: &str, now: Option<&str>) -> Result<Value, String> {
    let obj = EquationObject::from_payload(payload)?;
    let rekeyed = obj.rekey(Some(host), "clipboard", now)?;
    Ok(rekeyed.to_payload())
}
