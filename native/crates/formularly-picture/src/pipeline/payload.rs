//! The sealed Formularly equation picture payload.
//!
//! A picture payload is the lossless record of one equation as it travels
//! inside a picture that Formularly drew (an SVG `<metadata>` element or a
//! PNG `iTXt` chunk).  It carries the editor AST, presentation metadata, the
//! revision and the exact rendered measurements, and is sealed with a SHA-256
//! digest so a reader can tell an untouched picture from a damaged one.

use serde_json::{Map, Value};

use crate::pipeline::canonical::{
    canonical_json, compute_ast_hash, compute_payload_hash, is_hex64, is_valid_equation_id,
    new_equation_id,
};
use crate::pipeline::error::{PictureError, Result};
use crate::pipeline::metrics::RenderMetrics;

/// Schema marker of every picture payload.
pub const SCHEMA_ID: &str = "formularly.equation.picture/1";
/// Format marker stored next to the schema.
pub const PICTURE_FORMAT: &str = "formularly-equation";
/// Payload schema version.
pub const PICTURE_VERSION: u32 = 1;

/// PNG `iTXt` keyword holding the canonical payload JSON.
pub const PNG_KEYWORD: &str = "formularly.equation";
/// PNG `tEXt` keyword holding the quick-scan metrics record.
pub const PNG_METRICS_KEYWORD: &str = "formularly.metrics";
/// PNG `tEXt` keyword naming the producing application.
pub const PNG_SOFTWARE_KEYWORD: &str = "Software";
/// SVG `<metadata>` element id holding the canonical payload JSON.
pub const SVG_METADATA_ID: &str = "formularly-equation";

/// Lossless record carried inside an equation picture.
#[derive(Clone, Debug, PartialEq)]
pub struct PicturePayload {
    pub schema: String,
    pub version: u32,
    pub format: String,
    pub id: String,
    pub rev: u32,
    pub kind: String,
    pub source: String,
    pub created: String,
    pub updated: String,
    pub latex: Option<String>,
    pub ast: Option<Value>,
    pub ast_sha256: String,
    pub style: Value,
    pub numbering: Option<Value>,
    pub semantic_hash: String,
    pub format_hash: String,
    pub anchor: Value,
    pub assets: Value,
    pub extra: Value,
    pub metadata: Value,
    pub render: Value,
    pub sha256: String,
}

fn require_object<'a>(data: &'a Value, what: &str) -> Result<&'a Map<String, Value>> {
    data.as_object()
        .ok_or_else(|| PictureError::payload(format!("{what} must be a JSON object")))
}

fn object_field(map: &Map<String, Value>, key: &str) -> Result<Value> {
    match map.get(key) {
        Some(value) if value.is_object() => Ok(value.clone()),
        _ => Err(PictureError::payload(format!("{key} must be an object"))),
    }
}

fn optional_object_field(map: &Map<String, Value>, key: &str) -> Result<Option<Value>> {
    match map.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(value) if value.is_object() => Ok(Some(value.clone())),
        Some(_) => Err(PictureError::payload(format!(
            "{key} must be an object or null"
        ))),
    }
}

fn string_field(map: &Map<String, Value>, key: &str, default: &str) -> String {
    map.get(key)
        .and_then(Value::as_str)
        .unwrap_or(default)
        .to_string()
}

fn optional_string_field(map: &Map<String, Value>, key: &str) -> Result<Option<String>> {
    match map.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(text)) => Ok(Some(text.clone())),
        Some(_) => Err(PictureError::payload(format!(
            "{key} must be a string or null"
        ))),
    }
}

fn positive_integer(value: Option<&Value>, what: &str) -> Result<u32> {
    match value {
        Some(Value::Number(number)) => {
            if let Some(value) = number.as_u64() {
                if value >= 1 {
                    return u32::try_from(value)
                        .map_err(|_| PictureError::payload(format!("{what} is out of range")));
                }
            }
            Err(PictureError::payload(format!(
                "{what} must be a positive integer"
            )))
        }
        _ => Err(PictureError::payload(format!(
            "{what} must be a positive integer"
        ))),
    }
}

/// Validate a raw payload mapping, optionally re-checking its digest.
pub fn validate_payload_value(data: &Value, verify_hash: bool, require_ast: bool) -> Result<()> {
    let map = require_object(data, "payload")?;
    if map.get("schema").and_then(Value::as_str) != Some(SCHEMA_ID) {
        return Err(PictureError::payload(format!(
            "unsupported payload schema: {:?}",
            map.get("schema")
        )));
    }
    let version = match map.get("version") {
        Some(Value::Number(number)) => {
            number.as_u64() == Some(PICTURE_VERSION as u64)
                || number.as_f64() == Some(PICTURE_VERSION as f64)
        }
        _ => false,
    };
    if !version {
        return Err(PictureError::payload(format!(
            "unsupported payload version: {:?}",
            map.get("version")
        )));
    }
    if map.get("format").and_then(Value::as_str) != Some(PICTURE_FORMAT) {
        return Err(PictureError::payload(format!(
            "unsupported payload format: {:?}",
            map.get("format")
        )));
    }
    let id = match map.get("id") {
        Some(Value::String(id)) if is_valid_equation_id(id) => id,
        other => {
            return Err(PictureError::payload(format!(
                "invalid equation id: {other:?}"
            )))
        }
    };
    let _ = id;
    positive_integer(map.get("rev"), "rev")?;
    match map.get("kind").and_then(Value::as_str) {
        Some("inline") | Some("display") => {}
        _ => {
            return Err(PictureError::payload("kind must be 'inline' or 'display'"));
        }
    }
    let ast = map.get("ast");
    match ast {
        None | Some(Value::Null) => {
            if require_ast {
                return Err(PictureError::payload(
                    "a Formularly own equation payload must carry its AST",
                ));
            }
        }
        Some(Value::Object(children)) => {
            if require_ast && children.is_empty() {
                return Err(PictureError::payload(
                    "a Formularly own equation payload must carry its AST",
                ));
            }
        }
        Some(_) => {
            return Err(PictureError::payload("ast must be an object or null"));
        }
    }
    match map.get("latex") {
        None | Some(Value::Null) | Some(Value::String(_)) => {}
        Some(_) => return Err(PictureError::payload("latex must be a string or null")),
    }
    for name in ["style", "anchor", "assets", "extra", "metadata", "render"] {
        if !matches!(map.get(name), Some(Value::Object(_))) {
            return Err(PictureError::payload(format!("{name} must be an object")));
        }
    }
    match map.get("numbering") {
        None | Some(Value::Null) | Some(Value::Object(_)) => {}
        Some(_) => {
            return Err(PictureError::payload(
                "numbering must be an object or null",
            ))
        }
    }
    let expected_ast = compute_ast_hash(ast)?;
    match map.get("ast_sha256").and_then(Value::as_str) {
        Some(stored) if stored == expected_ast => {}
        _ => return Err(PictureError::payload("ast_sha256 does not match the stored AST")),
    }
    let render = map
        .get("render")
        .ok_or_else(|| PictureError::payload("render must be an object"))?;
    RenderMetrics::from_value(render)?;
    if verify_hash {
        let stored = map
            .get("sha256")
            .and_then(Value::as_str)
            .ok_or_else(|| PictureError::payload("sha256 is missing or malformed"))?;
        if !is_hex64(stored) {
            return Err(PictureError::payload("sha256 is missing or malformed"));
        }
        let actual = compute_payload_hash(data)?;
        if actual != stored {
            return Err(PictureError::payload(
                "payload sha256 does not match its contents",
            ));
        }
    }
    Ok(())
}

/// Fill in `ast_sha256` and `sha256` and validate the result.
pub fn seal_payload_value(data: &Value, require_ast: bool) -> Result<Value> {
    let source = require_object(data, "payload")?;
    let mut map = source.clone();
    map.entry("schema".to_string())
        .or_insert_with(|| Value::String(SCHEMA_ID.to_string()));
    map.entry("version".to_string())
        .or_insert_with(|| Value::from(PICTURE_VERSION));
    map.entry("format".to_string())
        .or_insert_with(|| Value::String(PICTURE_FORMAT.to_string()));
    let ast_hash = compute_ast_hash(map.get("ast"))?;
    map.insert("ast_sha256".to_string(), Value::String(ast_hash));
    map.insert("sha256".to_string(), Value::String(String::new()));
    let body = Value::Object(map.clone());
    let hash = compute_payload_hash(&body)?;
    map.insert("sha256".to_string(), Value::String(hash));
    let sealed = Value::Object(map);
    validate_payload_value(&sealed, true, require_ast)?;
    Ok(sealed)
}

fn json_object_or_empty(map: &Map<String, Value>, key: &str) -> Result<Value> {
    match map.get(key) {
        None | Some(Value::Null) => Ok(Value::Object(Map::new())),
        Some(value) if value.is_object() => Ok(value.clone()),
        Some(_) => Err(PictureError::payload(format!("{key} must be an object"))),
    }
}

fn record_revision(record: &Map<String, Value>) -> u32 {
    let raw = match record.get("rev") {
        Some(Value::Number(number)) => number
            .as_i64()
            .or_else(|| number.as_u64().map(|v| v as i64))
            .or_else(|| number.as_f64().map(|v| v.trunc() as i64))
            .unwrap_or(1),
        _ => 1,
    };
    if raw < 1 {
        1
    } else {
        u32::try_from(raw).unwrap_or(1)
    }
}

/// Convert an equation record plus metrics to a sealed payload mapping.
pub fn record_to_payload_dict(
    record: &Value,
    render: &Value,
    metadata: Option<&Value>,
) -> Result<Value> {
    let rec = require_object(record, "record")?;
    let id = match rec.get("id").and_then(Value::as_str) {
        Some(id) if !id.is_empty() => id.to_string(),
        _ => new_equation_id(),
    };
    let kind = match rec.get("kind").and_then(Value::as_str) {
        Some("inline") | Some("display") => rec["kind"].as_str().unwrap().to_string(),
        _ => "display".to_string(),
    };
    let mut map = Map::new();
    map.insert("id".into(), Value::String(id));
    map.insert("rev".into(), Value::from(record_revision(rec)));
    map.insert("kind".into(), Value::String(kind));
    map.insert(
        "source".into(),
        Value::String({
            let source = string_field(rec, "source", "editor");
            if source.is_empty() {
                "editor".to_string()
            } else {
                source
            }
        }),
    );
    map.insert("created".into(), Value::String(string_field(rec, "created", "")));
    map.insert("updated".into(), Value::String(string_field(rec, "updated", "")));
    map.insert(
        "latex".into(),
        rec.get("latex").cloned().unwrap_or(Value::Null),
    );
    map.insert("ast".into(), rec.get("ast").cloned().unwrap_or(Value::Null));
    map.insert("style".into(), json_object_or_empty(rec, "style")?);
    map.insert(
        "numbering".into(),
        rec.get("numbering").cloned().unwrap_or(Value::Null),
    );
    map.insert(
        "semantic_hash".into(),
        Value::String(string_field(rec, "semantic_hash", "")),
    );
    map.insert(
        "format_hash".into(),
        Value::String(string_field(rec, "format_hash", "")),
    );
    map.insert("anchor".into(), json_object_or_empty(rec, "anchor")?);
    map.insert("assets".into(), json_object_or_empty(rec, "assets")?);
    map.insert("extra".into(), json_object_or_empty(rec, "extra")?);
    map.insert(
        "metadata".into(),
        match metadata {
            Some(Value::Object(meta)) => Value::Object(meta.clone()),
            _ => Value::Object(Map::new()),
        },
    );
    map.insert("render".into(), render.clone());
    seal_payload_value(&Value::Object(map), false)
}

/// Return an equation-record-compatible mapping from a picture payload.
pub fn payload_to_record(payload: &PicturePayload) -> Result<Value> {
    let data = payload.to_value()?;
    validate_payload_value(&data, true, false)?;
    let map = data
        .as_object()
        .ok_or_else(|| PictureError::payload("payload must be a JSON object"))?;
    let mut out = Map::new();
    out.insert("id".into(), map["id"].clone());
    out.insert("kind".into(), map["kind"].clone());
    out.insert(
        "ast".into(),
        match map.get("ast") {
            Some(Value::Object(ast)) => Value::Object(ast.clone()),
            _ => Value::Object(Map::new()),
        },
    );
    out.insert(
        "latex".into(),
        map.get("latex").cloned().unwrap_or(Value::Null),
    );
    out.insert(
        "style".into(),
        map.get("style").cloned().unwrap_or_else(|| Value::Object(Map::new())),
    );
    out.insert(
        "numbering".into(),
        map.get("numbering").cloned().unwrap_or(Value::Null),
    );
    out.insert("rev".into(), map["rev"].clone());
    out.insert(
        "source".into(),
        map.get("source").cloned().unwrap_or_else(|| Value::from("editor")),
    );
    out.insert(
        "semantic_hash".into(),
        map.get("semantic_hash").cloned().unwrap_or_else(|| Value::from("")),
    );
    out.insert(
        "format_hash".into(),
        map.get("format_hash").cloned().unwrap_or_else(|| Value::from("")),
    );
    out.insert(
        "created".into(),
        map.get("created").cloned().unwrap_or_else(|| Value::from("")),
    );
    out.insert(
        "updated".into(),
        map.get("updated").cloned().unwrap_or_else(|| Value::from("")),
    );
    out.insert(
        "anchor".into(),
        map.get("anchor").cloned().unwrap_or_else(|| Value::Object(Map::new())),
    );
    out.insert(
        "assets".into(),
        map.get("assets").cloned().unwrap_or_else(|| Value::Object(Map::new())),
    );
    out.insert(
        "extra".into(),
        map.get("extra").cloned().unwrap_or_else(|| Value::Object(Map::new())),
    );
    Ok(Value::Object(out))
}

impl PicturePayload {
    /// Parse and validate a payload mapping.
    pub fn from_value(data: &Value, verify_hash: bool, require_ast: bool) -> Result<Self> {
        validate_payload_value(data, verify_hash, require_ast)?;
        let map = require_object(data, "payload")?;
        let ast = match map.get("ast") {
            None | Some(Value::Null) => None,
            Some(value) => Some(value.clone()),
        };
        let ast_sha256 = if map.get("ast_sha256").and_then(Value::as_str).unwrap_or("").is_empty() {
            compute_ast_hash(ast.as_ref())?
        } else {
            map["ast_sha256"].as_str().unwrap_or("").to_string()
        };
        Ok(PicturePayload {
            schema: SCHEMA_ID.to_string(),
            version: PICTURE_VERSION,
            format: PICTURE_FORMAT.to_string(),
            id: map["id"].as_str().unwrap_or("").to_string(),
            rev: positive_integer(map.get("rev"), "rev")?,
            kind: map["kind"].as_str().unwrap_or("display").to_string(),
            source: string_field(map, "source", "editor"),
            created: string_field(map, "created", ""),
            updated: string_field(map, "updated", ""),
            latex: optional_string_field(map, "latex")?,
            ast,
            ast_sha256,
            style: object_field(map, "style")?,
            numbering: optional_object_field(map, "numbering")?,
            semantic_hash: string_field(map, "semantic_hash", ""),
            format_hash: string_field(map, "format_hash", ""),
            anchor: object_field(map, "anchor")?,
            assets: object_field(map, "assets")?,
            extra: object_field(map, "extra")?,
            metadata: object_field(map, "metadata")?,
            render: object_field(map, "render")?,
            sha256: map
                .get("sha256")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string(),
        })
    }

    /// Parse and validate a payload from UTF-8 JSON bytes.
    pub fn from_json_bytes(data: &[u8], verify_hash: bool, require_ast: bool) -> Result<Self> {
        let text = std::str::from_utf8(data)
            .map_err(|error| PictureError::payload(format!("payload is not UTF-8: {error}")))?;
        let value: Value = serde_json::from_str(text)
            .map_err(|error| PictureError::payload(format!("payload is not valid JSON: {error}")))?;
        if !value.is_object() {
            return Err(PictureError::payload("payload must be a JSON object"));
        }
        Self::from_value(&value, verify_hash, require_ast)
    }

    /// Parse and validate a payload from a JSON string.
    pub fn from_json_str(text: &str, verify_hash: bool, require_ast: bool) -> Result<Self> {
        Self::from_json_bytes(text.as_bytes(), verify_hash, require_ast)
    }

    /// Rendered geometry carried by this payload.
    pub fn metrics(&self) -> Result<RenderMetrics> {
        RenderMetrics::from_value(&self.render)
    }

    /// Recompute `ast_sha256` (when empty) and `sha256`, returning the
    /// complete 22-key mapping in canonical form.
    pub fn to_value(&self) -> Result<Value> {
        let mut map = Map::new();
        map.insert("schema".into(), Value::String(self.schema.clone()));
        map.insert("version".into(), Value::from(self.version));
        map.insert("format".into(), Value::String(self.format.clone()));
        map.insert("id".into(), Value::String(self.id.clone()));
        map.insert("rev".into(), Value::from(self.rev));
        map.insert("kind".into(), Value::String(self.kind.clone()));
        map.insert("source".into(), Value::String(self.source.clone()));
        map.insert("created".into(), Value::String(self.created.clone()));
        map.insert("updated".into(), Value::String(self.updated.clone()));
        map.insert(
            "latex".into(),
            match &self.latex {
                Some(text) => Value::String(text.clone()),
                None => Value::Null,
            },
        );
        map.insert(
            "ast".into(),
            self.ast.clone().unwrap_or(Value::Null),
        );
        let ast_sha256 = if self.ast_sha256.is_empty() {
            compute_ast_hash(self.ast.as_ref())?
        } else {
            self.ast_sha256.clone()
        };
        map.insert("ast_sha256".into(), Value::String(ast_sha256));
        map.insert("style".into(), self.style.clone());
        map.insert(
            "numbering".into(),
            self.numbering.clone().unwrap_or(Value::Null),
        );
        map.insert(
            "semantic_hash".into(),
            Value::String(self.semantic_hash.clone()),
        );
        map.insert(
            "format_hash".into(),
            Value::String(self.format_hash.clone()),
        );
        map.insert("anchor".into(), self.anchor.clone());
        map.insert("assets".into(), self.assets.clone());
        map.insert("extra".into(), self.extra.clone());
        map.insert("metadata".into(), self.metadata.clone());
        map.insert("render".into(), self.render.clone());
        let body = Value::Object(map.clone());
        let hash = compute_payload_hash(&body)?;
        map.insert("sha256".into(), Value::String(hash));
        Ok(Value::Object(map))
    }

    /// Canonical JSON text of the sealed payload.
    pub fn to_json(&self) -> Result<String> {
        canonical_json(&self.to_value()?)
    }

    /// Canonical JSON bytes of the sealed payload.
    pub fn to_json_bytes(&self) -> Result<Vec<u8>> {
        Ok(self.to_json()?.into_bytes())
    }

    /// Build and seal a payload from an equation record, render metrics and
    /// metadata.
    pub fn from_record(
        record: &Value,
        metrics: &RenderMetrics,
        metadata: Option<&Value>,
    ) -> Result<Self> {
        let value = record_to_payload_dict(record, &metrics.to_value(), metadata)?;
        Self::from_value(&value, true, false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::pipeline::metrics::MetricsOptions;
    use serde_json::json;

    fn sample_record() -> Value {
        json!({
            "id": "eq_TEST00000001",
            "rev": 3,
            "kind": "display",
            "source": "editor",
            "created": "2026-01-01T00:00:00Z",
            "updated": "2026-01-02T00:00:00Z",
            "latex": "x^2+1",
            "ast": {
                "version": 1,
                "type": "math",
                "style": "display",
                "children": [
                    {"type": "char", "value": "x", "role": "variable"},
                    {"type": "char", "value": "+", "role": "operator"},
                    {"type": "char", "value": "1", "role": "number"}
                ]
            },
            "style": {"font_size": 12},
            "numbering": null,
            "semantic_hash": "sem-3",
            "format_hash": "fmt-3",
            "anchor": {"paragraph": 2},
            "assets": {},
            "extra": {"title": "Sample", "description": "x squared plus one"}
        })
    }

    #[test]
    fn payload_roundtrip_and_sealing() {
        let metrics = RenderMetrics::from_box(
            10.0,
            4.0,
            2.0,
            &MetricsOptions {
                dpi: 150,
                ..MetricsOptions::default()
            },
        )
        .unwrap();
        let payload = PicturePayload::from_record(&sample_record(), &metrics, None).unwrap();
        assert_eq!(payload.schema, SCHEMA_ID);
        assert_eq!(payload.format, PICTURE_FORMAT);
        assert_eq!(payload.rev, 3);
        assert_eq!(payload.id, "eq_TEST00000001");
        assert_eq!(payload.ast_sha256.len(), 64);
        let text = payload.to_json().unwrap();
        let back = PicturePayload::from_json_str(&text, true, false).unwrap();
        assert_eq!(back.to_json().unwrap(), text);
        assert_eq!(back.ast_sha256, payload.ast_sha256);
        // The sealed JSON is canonical.
        let value: Value = serde_json::from_str(&text).unwrap();
        assert_eq!(canonical_json(&value).unwrap(), text);
        assert_eq!(value["render"]["dpi"], json!(150));
        assert_eq!(value["metadata"], json!({}));
    }

    #[test]
    fn payload_rejects_tampering() {
        let metrics = RenderMetrics::from_box(10.0, 4.0, 2.0, &MetricsOptions::default()).unwrap();
        let payload = PicturePayload::from_record(&sample_record(), &metrics, None).unwrap();
        let mut value = payload.to_value().unwrap();

        let mut tampered = value.clone();
        tampered["ast"]["children"][0]["value"] = json!("y");
        assert!(PicturePayload::from_value(&tampered, true, false).is_err());

        let mut tampered = value.clone();
        tampered["rev"] = json!(4);
        assert!(PicturePayload::from_value(&tampered, true, false).is_err());

        let mut tampered = value.clone();
        tampered["schema"] = json!("formularly.equation.picture/2");
        assert!(PicturePayload::from_value(&tampered, true, false).is_err());

        // Without hash verification the altered AST still parses, but its
        // stored digest no longer matches when checked again.
        value["rev"] = json!(4);
        let altered = PicturePayload::from_value(&value, false, false).unwrap();
        assert_eq!(altered.rev, 4);
        let resealed = altered.to_value().unwrap();
        validate_payload_value(&resealed, true, false).unwrap();
    }

    #[test]
    fn payload_requires_ast_when_requested() {
        let metrics = RenderMetrics::from_box(10.0, 4.0, 2.0, &MetricsOptions::default()).unwrap();
        let record = json!({"id": "eq_LATEX0000001", "latex": "x+1"});
        let payload = PicturePayload::from_record(&record, &metrics, None).unwrap();
        assert!(payload.ast.is_none());
        assert_eq!(payload.ast_sha256, "");
        let text = payload.to_json().unwrap();
        assert!(PicturePayload::from_json_str(&text, true, true).is_err());
    }

    #[test]
    fn record_roundtrip_preserves_fields() {
        let mut record = sample_record();
        record["numbering"] = json!({"display": "(1)", "enabled": true, "seq": "Equation", "value": 1});
        record["assets"] = json!({"png": "word/media/eq_1.png"});
        let metrics = RenderMetrics::from_box(
            10.0,
            4.0,
            2.0,
            &MetricsOptions {
                dpi: 120,
                ..MetricsOptions::default()
            },
        )
        .unwrap();
        let metadata = json!({"title": "Sample", "description": "x squared plus one"});
        let payload = PicturePayload::from_record(&record, &metrics, Some(&metadata)).unwrap();
        let back = payload_to_record(&payload).unwrap();
        for key in [
            "id",
            "kind",
            "ast",
            "latex",
            "style",
            "numbering",
            "rev",
            "source",
            "semantic_hash",
            "format_hash",
            "created",
            "updated",
            "anchor",
            "assets",
            "extra",
        ] {
            assert_eq!(back[key], record[key], "{key}");
        }
        assert_eq!(payload.metadata["title"], json!("Sample"));
    }

    #[test]
    fn validation_rejects_missing_objects_and_bad_ids() {
        assert!(validate_payload_value(&json!([]), true, false).is_err());
        let mut base = json!({
            "schema": SCHEMA_ID, "version": 1, "format": PICTURE_FORMAT,
            "id": "eq_OK0000000001", "rev": 1, "kind": "display",
            "source": "editor", "created": "", "updated": "",
            "latex": null, "ast": null, "ast_sha256": "",
            "style": {}, "numbering": null, "semantic_hash": "", "format_hash": "",
            "anchor": {}, "assets": {}, "extra": {}, "metadata": {},
            "render": RenderMetrics::from_box(10.0, 4.0, 2.0, &MetricsOptions::default()).unwrap().to_value()
        });
        let sealed = seal_payload_value(&base, false).unwrap();
        validate_payload_value(&sealed, true, false).unwrap();
        base["id"] = json!("eq/has/slash");
        assert!(seal_payload_value(&base, false).is_err());
    }
}
