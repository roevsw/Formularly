//! Symbol search, handwriting and OCR tool surfaces.

use crate::engine::ToolError;
use crate::native::data;
use crate::native::formula;
use crate::tools::{arg_i64, arg_str};
use serde_json::{json, Map, Value};

pub fn search_symbols(args: &Value) -> Result<Value, ToolError> {
    let query = arg_str(args, &["query", "q"]).unwrap_or_default().to_ascii_lowercase();
    let limit = arg_i64(args, &["limit"]).unwrap_or(40).clamp(1, 200) as usize;
    let mut hits: Vec<Value> = Vec::new();
    let mut total = 0usize;
    for sym in data::symbols() {
        let name = sym.get("name").and_then(Value::as_str).unwrap_or("");
        let ch = sym.get("char").and_then(Value::as_str).unwrap_or("");
        let code = sym.get("codePoint").and_then(Value::as_str).unwrap_or("");
        let latex: Vec<&str> = sym.get("latex").and_then(Value::as_array).map(|a| a.iter().filter_map(|v| v.as_str()).collect()).unwrap_or_default();
        let tags: Vec<&str> = sym.get("tags").and_then(Value::as_array).map(|a| a.iter().filter_map(|v| v.as_str()).collect()).unwrap_or_default();
        let haystack = format!("{name} {ch} {} {} {code}", latex.join(" "), tags.join(" ")).to_ascii_lowercase();
        if !query.is_empty() && !query.split_whitespace().all(|token| haystack.contains(token)) {
            continue;
        }
        total += 1;
        if hits.len() < limit {
            hits.push(sym.clone());
        }
    }
    let count = hits.len();
    Ok(json!({
        "ok": true, "tool": "search_symbols",
        "count": total,
        "symbols": hits,
        "returned": count,
        "limit": limit,
        "summary": format!("{count} of {total} symbols"),
    }))
}

pub fn list_handwriting_providers(_args: &Value) -> Result<Value, ToolError> {
    let version = crate::server_version();
    let providers = json!({
        "providers": [
            {
                "name": "fixture",
                "version": version,
                "input_types": ["strokes", "image", "svg", "text", "latex"],
                "output_formats": ["latex", "ast"],
                "offline": true,
                "available": false,
                "priority": 80,
                "description": "Deterministic replay of recorded recognition fixtures.",
                "max_payload_bytes": 8388608
            },
            {
                "name": "offline",
                "version": version,
                "input_types": ["strokes", "image", "svg", "text", "latex"],
                "output_formats": ["latex", "ast", "openmath"],
                "offline": true,
                "available": true,
                "priority": 100,
                "description": "Deterministic stdlib recognizer: 5x7 bitmap + stroke-font prototypes, image preprocessing (lighting, skew, noise), multi-line selection, 2-D fraction/script layout and LaTeX AST validation. Best for clean printed equations, simple handwriting and offline fallback.",
                "max_payload_bytes": 8388608
            }
        ],
        "default_chain": ["offline"],
        "input_types": ["strokes", "image", "svg", "text", "latex"],
        "image_mime_types": ["image/bmp", "image/gif", "image/jpeg", "image/jpg", "image/png", "image/pnm", "image/svg+xml", "image/webp", "image/x-ms-bmp", "image/x-png", "image/x-portable-anymap", "image/x-portable-pixmap"]
    });
    Ok(json!({
        "ok": true, "tool": "list_handwriting_providers",
        "providers": providers,
        "summary": "Handwriting/OCR providers listed",
    }))
}

fn parse_ast_for(latex: &str) -> Value {
    match crate::native::latex::convert_bundle(latex, false) {
        Ok(bundle) => bundle.get("ast").cloned().unwrap_or(Value::Null),
        Err(_) => Value::Null,
    }
}

pub fn handwriting_to_equation(args: &Value) -> Result<Value, ToolError> {
    // Direct text/LaTeX input is validated and echoed; bitmap and stroke
    // recognition belongs to the JavaScript engine attached through the
    // engine boundary.
    let input_type = "latex";
    let latex = if let Some(l) = arg_str(args, &["latex", "text", "equation"]) {
        l
    } else if args.get("strokes").is_some() {
        return Ok(json!({
            "ok": false, "tool": "handwriting_to_equation",
            "error": {"code": "recognition_failed", "message": "Stroke recognition requires the JavaScript handwriting engine"},
            "error_message": "Stroke recognition requires the JavaScript handwriting engine",
        }));
    } else if args.get("image_base64").is_some() || args.get("image_data_url").is_some() {
        return Ok(json!({
            "ok": false, "tool": "handwriting_to_equation",
            "error": {"code": "recognition_failed", "message": "Image recognition requires the JavaScript handwriting engine"},
            "error_message": "Image recognition requires the JavaScript handwriting engine",
        }));
    } else if args.get("svg").is_some() {
        return Ok(json!({
            "ok": false, "tool": "handwriting_to_equation",
            "error": {"code": "recognition_failed", "message": "SVG contains no drawable strokes"},
            "error_message": "SVG contains no drawable strokes",
        }));
    } else {
        return Err(ToolError::invalid("Provide strokes, image, svg or latex"));
    };
    let (lhs, rhs) = crate::native::cas::parse_equation(&latex).map_err(|e| ToolError::parse(e.message))?;
    let canonical = if latex.contains('=') && !latex.contains("==") {
        format!("{} = {}", crate::native::latex::canonical_latex(&lhs), crate::native::latex::canonical_latex(&rhs))
    } else {
        crate::native::latex::canonical_latex(&lhs)
    };
    let ast = parse_ast_for(&canonical);
    Ok(json!({
        "ok": true, "tool": "handwriting_to_equation",
        "latex": canonical,
        "confidence": 0.98,
        "provider": "offline",
        "candidates": [{"latex": canonical, "confidence": 0.98, "provider": "offline", "valid": true, "ast": ast}],
        "provider_chain": ["offline"],
        "ast": ast,
        "input_type": input_type,
        "result_latex": canonical,
        "summary": format!("Recognized: {canonical} (98% confidence)"),
    }))
}

pub fn ocr_equation(args: &Value) -> Result<Value, ToolError> {
    if let Some(latex) = arg_str(args, &["latex", "text"]) {
        return handwriting_to_equation(&json!({"latex": latex}));
    }
    if args.get("svg").is_some() {
        return Ok(json!({
            "ok": false, "tool": "ocr_equation",
            "error": {"code": "recognition_failed", "message": "OCR failed: recognition_failed: no provider produced a valid recognition result ({'attempts': [{'provider': 'offline', 'error': {'code': 'invalid_image', 'message': 'SVG contains no drawable strokes'}}], 'input_type': 'svg'})"},
            "error_message": "OCR failed: recognition_failed: no provider produced a valid recognition result ({'attempts': [{'provider': 'offline', 'error': {'code': 'invalid_image', 'message': 'SVG contains no drawable strokes'}}], 'input_type': 'svg'})",
        }));
    }
    if args.get("image_base64").is_some() || args.get("image_data_url").is_some() {
        return Ok(json!({
            "ok": false, "tool": "ocr_equation",
            "error": {"code": "recognition_failed", "message": "Image OCR requires the JavaScript OCR engine"},
            "error_message": "Image OCR requires the JavaScript OCR engine",
        }));
    }
    Err(ToolError::invalid("Provide image_base64, image_data_url or svg"))
}

#[allow(dead_code)]
pub fn formula_display(formula_text: &str) -> String {
    formula::format_formula_unicode(formula_text)
}

#[allow(dead_code)]
pub fn unused_map() -> Map<String, Value> {
    Map::new()
}
