//! The canonical Formularly equation payload schema.
//!
//! One payload document travels through every carrier (the OLE compound file,
//! the picture metadata and the package store).  Its format marker is
//! `format: "formularly-equation"` and its format version is the integer
//! field `version` (currently `1`).  Documents produced by the earlier
//! embedded-object writers said `format_version` instead; readers accept
//! that spelling as an alias and the writers here always emit `version`.
//!
//! This module owns the schema rules that readers share: the version alias
//! resolution, the embedded-object structure checks and the content hashes
//! that keep an edited payload self-consistent.

use serde_json::{Map, Value};

use crate::canonical::{ast_hash, format_hash, payload_hash, semantic_hash};
use crate::constants::{PAYLOAD_FORMAT, PAYLOAD_VERSION};

/// Canonical field carrying the payload format version.
pub const VERSION_FIELD: &str = "version";
/// Legacy alias for [`VERSION_FIELD`], accepted on input only.
pub const VERSION_ALIAS_FIELD: &str = "format_version";
/// Fields that carry the payload format stamp and version.
pub const FORMAT_FIELDS: [&str; 3] = ["format", VERSION_FIELD, VERSION_ALIAS_FIELD];

fn is_number(value: &Value) -> Option<f64> {
    value.as_f64().filter(|number| number.is_finite())
}

fn version_field(map: &Map<String, Value>, key: &str) -> Option<Option<i64>> {
    match map.get(key) {
        None | Some(Value::Null) => Some(None),
        Some(Value::Number(number)) => number.as_i64().map(Some),
        Some(_) => None,
    }
}

/// The payload format version declared by a payload object.
///
/// The canonical field is `version`; the legacy `format_version` field is
/// accepted as an alias.  When both are present they must hold the same
/// integer.  Returns `None` when neither field carries an integer or when the
/// two disagree.
pub fn payload_version(payload: &Value) -> Option<i64> {
    let map = payload.as_object()?;
    let canonical = version_field(map, VERSION_FIELD)?;
    let alias = version_field(map, VERSION_ALIAS_FIELD)?;
    match (canonical, alias) {
        (Some(a), Some(b)) if a == b => Some(a),
        (Some(a), None) => Some(a),
        (None, Some(b)) => Some(b),
        _ => None,
    }
}

/// True when the payload declares the current payload format version, either
/// through the canonical `version` field or through the legacy alias.
pub fn has_current_version(payload: &Value) -> bool {
    payload_version(payload) == Some(PAYLOAD_VERSION)
}

/// True when the payload carries the current format marker and version.
pub fn is_current_payload(payload: &Value) -> bool {
    payload.get("format").and_then(Value::as_str) == Some(PAYLOAD_FORMAT)
        && has_current_version(payload)
}

/// Replace the legacy `format_version` alias with the canonical `version`
/// field and drop a duplicate alias.  Returns true when the object changed.
pub fn canonicalise_version_field(payload: &mut Value) -> bool {
    let Some(map) = payload.as_object_mut() else {
        return false;
    };
    let Some(canonical) = version_field(map, VERSION_FIELD) else {
        return false;
    };
    let Some(alias) = version_field(map, VERSION_ALIAS_FIELD) else {
        return false;
    };
    let Some(alias) = alias else {
        return false;
    };
    match canonical {
        Some(value) if value != alias => false,
        Some(_) => {
            map.remove(VERSION_ALIAS_FIELD);
            true
        }
        None => {
            map.remove(VERSION_ALIAS_FIELD);
            map.insert(VERSION_FIELD.to_string(), Value::Number(alias.into()));
            true
        }
    }
}

/// Recompute the four content hashes of a payload that already carries a
/// `hashes` object.
///
/// Documents without a `hashes` record are left alone.  Returns true when the
/// hashes were recomputed.
pub fn reseal_hashes(payload: &mut Value) -> bool {
    let Some(map) = payload.as_object_mut() else {
        return false;
    };
    if !matches!(map.get("hashes"), Some(Value::Object(_))) {
        return false;
    }
    let ast = map.get("ast").cloned().unwrap_or(Value::Null);
    let style = map.get("style").cloned();
    let render = map.get("render").cloned();
    let (Ok(ast_digest), Ok(semantic_digest), Ok(format_digest)) = (
        ast_hash(&ast),
        semantic_hash(&ast),
        format_hash(&ast, style.as_ref(), render.as_ref()),
    ) else {
        return false;
    };
    let Some(Value::Object(hashes)) = map.get_mut("hashes") else {
        return false;
    };
    hashes.insert("ast".to_string(), Value::String(ast_digest));
    hashes.insert("semantic".to_string(), Value::String(semantic_digest));
    hashes.insert("format".to_string(), Value::String(format_digest));
    hashes.remove("payload");
    let digest = payload_hash(&Value::Object(map.clone()));
    let Ok(digest) = digest else {
        return false;
    };
    if let Some(Value::Object(hashes)) = map.get_mut("hashes") {
        hashes.insert("payload".to_string(), Value::String(digest));
    }
    true
}

/// Validate the structure of an embedded-object payload.
///
/// This is the reader-side schema used for payloads stored in OLE objects and
/// hand-off files.  It accepts the partial records earlier writers produced
/// (fields that the canonical document model requires may be absent) while
/// checking every field that is present.  Returns every problem found; an
/// empty list means the payload is valid.
pub fn validate_embedded_payload(payload: &Value) -> Vec<String> {
    let mut errors: Vec<String> = Vec::new();
    let Some(map) = payload.as_object() else {
        return vec!["payload must be a JSON object".to_string()];
    };
    if map.get("format").and_then(Value::as_str) != Some(PAYLOAD_FORMAT) {
        errors.push(format!("format must be {PAYLOAD_FORMAT:?}"));
    }
    if !has_current_version(payload) {
        errors.push(format!("{VERSION_FIELD} must be {PAYLOAD_VERSION}"));
    }
    match map.get("id") {
        Some(Value::String(eq_id)) if !eq_id.is_empty() => {
            if eq_id.chars().count() > 128 {
                errors.push("id must not exceed 128 characters".to_string());
            }
        }
        _ => errors.push("id must be a non-empty string".to_string()),
    }
    if let Some(rev) = map.get("rev") {
        let ok = rev.as_i64().map(|value| value >= 1).unwrap_or(false);
        if !ok {
            errors.push("rev must be a positive integer".to_string());
        }
    }
    if let Some(kind) = map.get("kind") {
        match kind.as_str() {
            Some("inline") | Some("display") => {}
            _ => errors.push("kind must be 'inline' or 'display'".to_string()),
        }
    }
    if let Some(ast) = map.get("ast") {
        if !ast.is_object() {
            errors.push("ast must be an object".to_string());
        }
    }
    if let Some(latex) = map.get("latex") {
        if !(latex.is_string() || latex.is_null()) {
            errors.push("latex must be a string or null".to_string());
        }
    }
    for key in ["source", "semantic_hash", "format_hash", "created", "updated"] {
        if let Some(value) = map.get(key) {
            if !value.is_null() && !value.is_string() {
                errors.push(format!("{key} must be a string"));
            }
        }
    }
    for key in ["style", "anchor", "assets", "extra"] {
        if let Some(value) = map.get(key) {
            if !value.is_null() && !value.is_object() {
                errors.push(format!("{key} must be an object"));
            }
        }
    }
    if let Some(numbering) = map.get("numbering") {
        if !numbering.is_null() && !numbering.is_object() {
            errors.push("numbering must be an object or null".to_string());
        }
    }
    if let Some(render) = map.get("render") {
        let Some(render_map) = render.as_object() else {
            errors.push("render must be an object".to_string());
            return errors;
        };
        for key in [
            "width_pt",
            "height_pt",
            "baseline_pt",
            "depth_pt",
            "baseline_from_top_pt",
        ] {
            if let Some(value) = render_map.get(key) {
                let ok = is_number(value).map(|number| number >= 0.0).unwrap_or(false);
                if !ok {
                    errors.push(format!(
                        "render.{key} must be a finite non-negative number"
                    ));
                }
            }
        }
        if let (Some(baseline), Some(depth)) = (
            render_map.get("baseline_pt").and_then(is_number),
            render_map.get("depth_pt").and_then(is_number),
        ) {
            if (baseline - depth).abs() > 0.01 {
                errors.push("render.baseline_pt and render.depth_pt disagree".to_string());
            }
        }
        if let (Some(baseline), Some(height)) = (
            embedded_baseline_pt(render_map),
            render_map.get("height_pt").and_then(is_number),
        ) {
            if baseline > height + 0.01 {
                errors.push("render baseline must not exceed render.height_pt".to_string());
            }
        }
        if let (Some(top), Some(height)) = (
            render_map.get("baseline_from_top_pt").and_then(is_number),
            render_map.get("height_pt").and_then(is_number),
        ) {
            if height - top < -0.01 {
                errors.push("render.baseline_from_top_pt must not exceed height_pt".to_string());
            }
        }
        if let Some(digest) = render_map.get("preview_sha256") {
            if !digest.is_null() {
                let ok = digest
                    .as_str()
                    .map(|text| {
                        text.len() == 64
                            && text
                                .bytes()
                                .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
                    })
                    .unwrap_or(false);
                if !ok {
                    errors.push(
                        "render.preview_sha256 must be a lowercase SHA-256 hex digest".to_string(),
                    );
                }
            }
        }
        for key in ["width_px", "height_px", "preview_bytes", "px_width", "px_height"] {
            if let Some(value) = render_map.get(key) {
                let ok = value.as_i64().map(|number| number >= 0).unwrap_or(false);
                if !value.is_null() && !ok {
                    errors.push(format!("render.{key} must be a non-negative integer"));
                }
            }
        }
        if let Some(dpi) = render_map.get("dpi") {
            if !dpi.is_null() {
                let ok = is_number(dpi).map(|number| number > 0.0).unwrap_or(false);
                if !ok {
                    errors.push("render.dpi must be a positive number".to_string());
                }
            }
        }
    }
    errors
}

fn embedded_baseline_pt(render: &Map<String, Value>) -> Option<f64> {
    for key in ["baseline_pt", "depth_pt"] {
        if let Some(value) = render.get(key).and_then(is_number) {
            return Some(value);
        }
    }
    if let (Some(height), Some(top)) = (
        render.get("height_pt").and_then(is_number),
        render.get("baseline_from_top_pt").and_then(is_number),
    ) {
        return Some(height - top);
    }
    render
        .get("position_halfpoints")
        .and_then(is_number)
        .map(|position| -position / 2.0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn canonical() -> Value {
        json!({
            "format": "formularly-equation",
            "version": 1,
            "id": "eq_0123456789AB",
            "rev": 2,
            "kind": "display",
            "ast": {"version": 1, "type": "math", "style": "display", "children": []},
            "latex": "x^2",
            "render": {"width_pt": 10.0, "height_pt": 5.0, "baseline_pt": 1.0},
        })
    }

    #[test]
    fn canonical_version_is_read_and_the_legacy_alias_is_accepted() {
        let payload = canonical();
        assert_eq!(payload_version(&payload), Some(1));
        assert!(has_current_version(&payload));
        assert!(is_current_payload(&payload));

        let mut legacy = canonical();
        legacy.as_object_mut().unwrap().remove("version");
        legacy["format_version"] = json!(1);
        assert_eq!(payload_version(&legacy), Some(1));
        assert!(has_current_version(&legacy));
        assert!(validate_embedded_payload(&legacy).is_empty());

        // Both spellings may appear as long as they agree.
        let mut both = canonical();
        both["format_version"] = json!(1);
        assert_eq!(payload_version(&both), Some(1));
        assert!(validate_embedded_payload(&both).is_empty());

        // Disagreeing or malformed version fields are refused.
        let mut disagree = canonical();
        disagree["format_version"] = json!(2);
        assert_eq!(payload_version(&disagree), None);
        assert!(!has_current_version(&disagree));
        assert!(validate_embedded_payload(&disagree)
            .iter()
            .any(|error| error == "version must be 1"));

        let mut wrong = canonical();
        wrong["version"] = json!(2);
        assert_eq!(payload_version(&wrong), Some(2));
        assert!(!has_current_version(&wrong));

        let mut text = canonical();
        text["version"] = json!("1");
        assert_eq!(payload_version(&text), None);
        let mut boolean = canonical();
        boolean["version"] = json!(true);
        assert_eq!(payload_version(&boolean), None);
        let mut missing = canonical();
        missing.as_object_mut().unwrap().remove("version");
        assert_eq!(payload_version(&missing), None);
        assert_eq!(payload_version(&json!([])), None);
    }

    #[test]
    fn canonicalisation_renames_the_alias_and_drops_duplicates() {
        let mut legacy = canonical();
        legacy.as_object_mut().unwrap().remove("version");
        legacy["format_version"] = json!(1);
        assert!(canonicalise_version_field(&mut legacy));
        assert_eq!(legacy["version"], 1);
        assert!(legacy.get("format_version").is_none());
        assert!(!canonicalise_version_field(&mut legacy));

        let mut both = canonical();
        both["format_version"] = json!(1);
        assert!(canonicalise_version_field(&mut both));
        assert!(both.get("format_version").is_none());
        assert_eq!(both["version"], 1);

        let mut disagree = canonical();
        disagree["format_version"] = json!(2);
        assert!(!canonicalise_version_field(&mut disagree));
        assert_eq!(disagree["version"], 1);
        assert_eq!(disagree["format_version"], 2);
    }

    #[test]
    fn embedded_validator_reports_each_bad_field() {
        let bad = json!({
            "format": "other",
            "version": 2,
            "id": "",
            "rev": 0,
            "kind": "sideways",
            "ast": [],
            "latex": 5,
            "style": "bold",
            "numbering": "one",
            "render": {
                "width_pt": -1,
                "height_pt": 10,
                "baseline_pt": 12,
                "depth_pt": 9,
                "preview_bytes": -3,
            },
        });
        let joined = validate_embedded_payload(&bad).join("\n");
        for needle in [
            "format must be",
            "version must be 1",
            "id must be a non-empty string",
            "rev must be a positive integer",
            "kind must be 'inline' or 'display'",
            "ast must be an object",
            "latex must be a string or null",
            "style must be an object",
            "numbering must be an object or null",
            "render.width_pt must be a finite non-negative number",
            "render.baseline_pt and render.depth_pt disagree",
            "render.preview_bytes must be a non-negative integer",
        ] {
            assert!(joined.contains(needle), "missing {needle:?} in {joined}");
        }
        assert_eq!(
            validate_embedded_payload(&json!([])),
            vec!["payload must be a JSON object"]
        );
        assert!(validate_embedded_payload(&canonical()).is_empty());
    }

    #[test]
    fn resealing_keeps_content_hashes_consistent() {
        let mut payload = canonical();
        payload["hashes"] = json!({
            "ast": "0".repeat(64),
            "semantic": "0".repeat(64),
            "format": "0".repeat(64),
            "payload": "0".repeat(64),
        });
        assert!(reseal_hashes(&mut payload));
        let hashes = payload["hashes"].as_object().unwrap();
        assert_eq!(hashes["ast"], json!(ast_hash(&payload["ast"]).unwrap()));
        assert_eq!(
            hashes["semantic"],
            json!(semantic_hash(&payload["ast"]).unwrap())
        );
        assert_eq!(
            hashes["format"],
            json!(format_hash(
                &payload["ast"],
                payload.get("style"),
                payload.get("render")
            )
            .unwrap())
        );
        assert_eq!(
            hashes["payload"],
            json!(payload_hash(&payload).unwrap())
        );
        // A payload without a hashes block is left untouched.
        let mut plain = canonical();
        assert!(!reseal_hashes(&mut plain));
        assert!(plain.get("hashes").is_none());
    }
}
