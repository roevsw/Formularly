//! Document and picture export endpoints (`/api/export/{docx,pptx,png,svg}`).
//!
//! The request parsing and validation live here; the actual file writers are
//! supplied by an [`ExportBackend`] (the OOXML writer crate and the picture
//! crate). The built-in [`NoExportBackend`] reports a structured 503 rather
//! than returning an empty or invalid file.

use crate::http::Response;
use serde_json::{json, Value};

/// An export failure with a stable code and HTTP status.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExportError {
    pub status: u16,
    pub code: String,
    pub message: String,
}

impl ExportError {
    pub fn new(status: u16, code: &str, message: impl Into<String>) -> Self {
        Self {
            status,
            code: code.to_string(),
            message: message.into(),
        }
    }
}

impl std::fmt::Display for ExportError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for ExportError {}

/// One equation entry in a docx/pptx export request.
#[derive(Debug, Clone, PartialEq)]
pub struct EquationEntry {
    pub latex: Option<String>,
    pub ast: Option<Value>,
    pub description: Option<String>,
    pub numbered: bool,
    pub raw: Value,
}

impl EquationEntry {
    fn from_value(value: &Value) -> Option<EquationEntry> {
        let map = value.as_object()?;
        Some(EquationEntry {
            latex: map.get("latex").and_then(|v| v.as_str()).map(String::from),
            ast: map.get("ast").cloned().filter(|v| !v.is_null()),
            description: map.get("description").and_then(|v| v.as_str()).map(String::from),
            numbered: map.get("numbered").and_then(|v| v.as_bool()).unwrap_or(false),
            raw: value.clone(),
        })
    }
}

/// Parsed `POST /api/export/docx` or `/api/export/pptx` request.
#[derive(Debug, Clone, PartialEq)]
pub struct DocumentExportRequest {
    /// `docx` or `pptx`.
    pub format: String,
    pub title: String,
    pub equations: Vec<EquationEntry>,
    pub numbered: bool,
    pub render_fallback: bool,
    pub description: String,
    pub fontsize: Option<f64>,
    pub raw: Value,
}

impl DocumentExportRequest {
    pub fn parse(format: &str, body: &Value) -> Result<Self, ExportError> {
        let map = body
            .as_object()
            .ok_or_else(|| ExportError::new(400, "invalid_request", "Request body must be a JSON object"))?;
        let title = match map.get("title") {
            None | Some(Value::Null) => "Equation".to_string(),
            Some(Value::String(s)) if !s.trim().is_empty() => s.clone(),
            Some(Value::String(_)) => "Equation".to_string(),
            Some(_) => return Err(ExportError::new(400, "invalid_request", "'title' must be text")),
        };
        let equations: Vec<EquationEntry> = match map.get("equations") {
            Some(Value::Array(items)) => {
                let mut out = Vec::with_capacity(items.len());
                for (index, item) in items.iter().enumerate() {
                    let entry = EquationEntry::from_value(item).ok_or_else(|| {
                        ExportError::new(
                            400,
                            "invalid_request",
                            format!("equations[{index}] must be an object"),
                        )
                    })?;
                    out.push(entry);
                }
                out
            }
            None | Some(Value::Null) => {
                if !map.contains_key("latex") && !map.contains_key("ast") {
                    return Err(ExportError::new(
                        400,
                        "invalid_request",
                        "Provide 'equations' or a single 'latex'/'ast'",
                    ));
                }
                vec![EquationEntry {
                    latex: map.get("latex").and_then(|v| v.as_str()).map(String::from),
                    ast: map.get("ast").cloned().filter(|v| !v.is_null()),
                    description: map.get("description").and_then(|v| v.as_str()).map(String::from),
                    numbered: map.get("numbered").and_then(|v| v.as_bool()).unwrap_or(false),
                    raw: json!({
                        "latex": map.get("latex").cloned().unwrap_or(Value::Null),
                        "ast": map.get("ast").cloned().unwrap_or(Value::Null),
                        "description": map.get("description").cloned().unwrap_or(Value::Null),
                        "numbered": map.get("numbered").cloned().unwrap_or(Value::Bool(false)),
                    }),
                }]
            }
            Some(_) => {
                return Err(ExportError::new(
                    400,
                    "invalid_request",
                    "'equations' must be an array",
                ))
            }
        };
        if equations.is_empty() {
            return Err(ExportError::new(
                400,
                "invalid_request",
                "At least one equation is required",
            ));
        }
        let fontsize = match map.get("fontsize").or_else(|| map.get("font_size")) {
            None | Some(Value::Null) => None,
            Some(Value::Number(n)) => n.as_f64(),
            Some(_) => return Err(ExportError::new(400, "invalid_request", "'fontsize' must be a number")),
        };
        Ok(DocumentExportRequest {
            format: format.to_string(),
            title,
            equations,
            numbered: map.get("numbered").and_then(|v| v.as_bool()).unwrap_or(false),
            render_fallback: map.get("render_fallback").and_then(|v| v.as_bool()).unwrap_or(false),
            description: map
                .get("description")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string(),
            fontsize,
            raw: body.clone(),
        })
    }
}

/// Parsed `POST /api/export/svg` or `/api/export/png` request.
#[derive(Debug, Clone, PartialEq)]
pub struct ImageExportRequest {
    /// `svg` or `png`.
    pub format: String,
    pub latex: Option<String>,
    pub ast: Option<Value>,
    pub font_size: f64,
    pub color: String,
    pub title: String,
    pub raw: Value,
}

impl ImageExportRequest {
    pub fn parse(format: &str, body: &Value) -> Result<Self, ExportError> {
        let map = body
            .as_object()
            .ok_or_else(|| ExportError::new(400, "invalid_request", "Request body must be a JSON object"))?;
        let latex = map.get("latex").and_then(|v| v.as_str()).map(String::from);
        let ast = map.get("ast").cloned().filter(|v| !v.is_null());
        if latex.as_deref().map(|s| s.trim().is_empty()).unwrap_or(true) && ast.is_none() {
            return Err(ExportError::new(
                400,
                "invalid_request",
                "Provide 'latex' or 'ast'",
            ));
        }
        let font_size = match map.get("font_size").or_else(|| map.get("fontSize")) {
            None | Some(Value::Null) => 24.0,
            Some(Value::Number(n)) => n.as_f64().unwrap_or(24.0),
            Some(_) => return Err(ExportError::new(400, "invalid_request", "'font_size' must be a number")),
        };
        if !(1.0..=1000.0).contains(&font_size) {
            return Err(ExportError::new(
                400,
                "invalid_request",
                "'font_size' must be between 1 and 1000",
            ));
        }
        let color = match map.get("color") {
            None | Some(Value::Null) => "#111827".to_string(),
            Some(Value::String(s)) if !s.trim().is_empty() => s.clone(),
            Some(_) => return Err(ExportError::new(400, "invalid_request", "'color' must be text")),
        };
        let title = match map.get("title") {
            None | Some(Value::Null) => "equation".to_string(),
            Some(Value::String(s)) if !s.trim().is_empty() => s.clone(),
            Some(Value::String(_)) => "equation".to_string(),
            Some(_) => return Err(ExportError::new(400, "invalid_request", "'title' must be text")),
        };
        Ok(ImageExportRequest {
            format: format.to_string(),
            latex,
            ast,
            font_size,
            color,
            title,
            raw: body.clone(),
        })
    }
}

/// A generated file ready to send.
#[derive(Debug, Clone)]
pub struct ExportedFile {
    pub bytes: Vec<u8>,
    pub content_type: String,
    pub filename: Option<String>,
    /// Optional equation validation report echoed in `X-Equation-Validation`.
    pub validation: Option<Value>,
}

impl ExportedFile {
    pub fn new(bytes: Vec<u8>, content_type: &str) -> Self {
        Self {
            bytes,
            content_type: content_type.to_string(),
            filename: None,
            validation: None,
        }
    }
}

/// Writers for docx/pptx documents and SVG/PNG pictures.
pub trait ExportBackend: Send + Sync {
    fn export_document(&self, request: &DocumentExportRequest) -> Result<ExportedFile, ExportError>;
    fn export_image(&self, request: &ImageExportRequest) -> Result<ExportedFile, ExportError>;

    /// Backend capabilities advertised by `/api/health`.
    fn capabilities(&self) -> Value {
        json!({"docx": true, "pptx": true, "svg": true, "png": true})
    }
}

/// Fallback backend used when no writer was wired into the server.
pub struct NoExportBackend;

impl ExportBackend for NoExportBackend {
    fn export_document(&self, request: &DocumentExportRequest) -> Result<ExportedFile, ExportError> {
        Err(ExportError::new(
            503,
            "export_unavailable",
            format!(
                "{} export is not available in this build",
                request.format.to_ascii_uppercase()
            ),
        ))
    }

    fn export_image(&self, request: &ImageExportRequest) -> Result<ExportedFile, ExportError> {
        Err(ExportError::new(
            503,
            "export_unavailable",
            format!(
                "{} export is not available in this build",
                request.format.to_ascii_uppercase()
            ),
        ))
    }

    fn capabilities(&self) -> Value {
        json!({"docx": false, "pptx": false, "svg": false, "png": false})
    }
}

pub fn content_type_for(format: &str) -> &'static str {
    match format {
        "docx" => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "pptx" => "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        _ => "application/octet-stream",
    }
}

/// Replace characters that are invalid in file names and append the format
/// extension.
pub fn safe_filename(name: &str, ext: &str) -> String {
    let mut base = String::new();
    for ch in name.chars() {
        if matches!(ch, '\\' | '/' | ':' | '*' | '?' | '"' | '<' | '>' | '|') {
            base.push('-');
        } else if (ch as u32) < 0x20 {
            continue;
        } else {
            base.push(ch);
        }
    }
    let trimmed = base.trim();
    let chosen = if trimmed.is_empty() { "equation" } else { trimmed };
    let limited: String = chosen.chars().take(80).collect();
    format!("{limited}.{ext}")
}

/// Turn an [`ExportedFile`] into an HTTP response.
pub fn to_response(file: ExportedFile, format: &str, default_title: &str) -> Response {
    let content_type = if file.content_type.is_empty() {
        content_type_for(format).to_string()
    } else {
        file.content_type.clone()
    };
    let filename = file
        .filename
        .unwrap_or_else(|| safe_filename(default_title, format));
    let mut response = Response::bytes(200, &content_type, file.bytes);
    response
        .headers
        .set("Content-Disposition", format!("attachment; filename=\"{filename}\""));
    response.headers.set("Cache-Control", "no-store");
    response.headers.set("X-Content-Type-Options", "nosniff");
    if let Some(validation) = file.validation {
        let text = serde_json::to_string(&validation).unwrap_or_else(|_| "{}".into());
        response.headers.set("X-Equation-Validation", text);
    }
    response
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn document_request_parses_single_and_multiple_equations() {
        let single = DocumentExportRequest::parse(
            "docx",
            &json!({"title": "Test", "latex": "x^2", "numbered": true, "fontsize": 16}),
        )
        .unwrap();
        assert_eq!(single.format, "docx");
        assert_eq!(single.equations.len(), 1);
        assert_eq!(single.equations[0].latex.as_deref(), Some("x^2"));
        assert!(single.numbered);
        assert_eq!(single.fontsize, Some(16.0));

        let multiple = DocumentExportRequest::parse(
            "pptx",
            &json!({"equations": [{"latex": "a"}, {"ast": {"type": "math"}, "description": "d"}]}),
        )
        .unwrap();
        assert_eq!(multiple.title, "Equation");
        assert_eq!(multiple.equations.len(), 2);
        assert_eq!(multiple.equations[1].description.as_deref(), Some("d"));

        assert!(DocumentExportRequest::parse("docx", &json!({})).is_err());
        assert!(DocumentExportRequest::parse("docx", &json!({"equations": "x"})).is_err());
        assert!(DocumentExportRequest::parse("docx", &json!({"equations": []})).is_err());
        assert!(DocumentExportRequest::parse("docx", &json!([])).is_err());
    }

    #[test]
    fn image_request_validates_inputs() {
        let req = ImageExportRequest::parse("png", &json!({"latex": "x", "font_size": 32, "color": "#000"})).unwrap();
        assert_eq!(req.font_size, 32.0);
        assert_eq!(req.color, "#000");
        assert!(ImageExportRequest::parse("svg", &json!({})).is_err());
        assert!(ImageExportRequest::parse("svg", &json!({"latex": "x", "font_size": 0})).is_err());
        assert!(ImageExportRequest::parse("svg", &json!({"latex": "x", "font_size": "big"})).is_err());
        let default = ImageExportRequest::parse("svg", &json!({"latex": "x"})).unwrap();
        assert_eq!(default.font_size, 24.0);
        assert_eq!(default.color, "#111827");
        assert_eq!(default.title, "equation");
    }

    #[test]
    fn safe_filenames() {
        assert_eq!(safe_filename("a/b:c", "docx"), "a-b-c.docx");
        assert_eq!(safe_filename("", "svg"), "equation.svg");
        assert_eq!(safe_filename("  ", "png"), "equation.png");
        assert_eq!(safe_filename(&"x".repeat(200), "svg").len(), 84);
    }

    #[test]
    fn no_export_backend_reports_unavailable() {
        let backend = NoExportBackend;
        let request = DocumentExportRequest::parse("docx", &json!({"latex": "x"})).unwrap();
        let err = backend.export_document(&request).unwrap_err();
        assert_eq!(err.status, 503);
        assert_eq!(err.code, "export_unavailable");
        assert!(err.message.contains("DOCX"));
        assert_eq!(backend.capabilities()["docx"], false);
    }
}
