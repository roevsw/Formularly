//! In-place conversion of PowerPoint equations to Formularly's own OLE
//! picture frames.
//!
//! Both Office Math equations on slides and picture anchors written by
//! earlier releases are rebuilt as `p:oleObj` frames (`Formularly.Equation`)
//! with a vector EMF picture and the canonical payload, at the same slide
//! position and size.  Numbered equations are renumbered sequentially and
//! receive the canonical `(1)` companion text boxes.

use crate::args::{CliError, CliResult};
use crate::engine::{Engine, DEFAULT_COLOR, DEFAULT_DPI, DEFAULT_FONT_PT};
use crate::packages::validate_package;
use crate::payload::{
    build_equation_with_identity, EquationIdentity, EquationRequest, SOURCES,
};
use formularly_ooxml::pptx::{
    LegacySlideEquation, Picture as PptxPicture, PictureFormat as PptxFormat, PptxDeck,
    PptxEquation, SlideAnchorKind,
};
use formularly_picture::{render_picture, PictureOptions};
use serde_json::{json, Value};

fn default_out(input: &str, suffix: &str) -> String {
    let path = std::path::Path::new(input);
    let stem = path
        .file_stem()
        .and_then(|value| value.to_str())
        .unwrap_or("document");
    let ext = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or("pptx");
    let parent = path.parent().unwrap_or_else(|| std::path::Path::new(""));
    let name = format!("{stem}.{suffix}.{ext}");
    if parent.as_os_str().is_empty() {
        name
    } else {
        parent.join(name).to_string_lossy().to_string()
    }
}

fn write_bytes(path: &str, bytes: &[u8]) -> CliResult<()> {
    if let Some(parent) = std::path::Path::new(path).parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent).map_err(|error| {
                CliError::failure(format!("cannot create {}: {error}", parent.display()))
            })?;
        }
    }
    std::fs::write(path, bytes)
        .map_err(|error| CliError::failure(format!("cannot write {path}: {error}")))
}

fn valid_timestamp(value: Option<&Value>) -> Option<String> {
    let text = value?.as_str()?;
    if text.len() == 20
        && text.ends_with('Z')
        && text.as_bytes().get(4) == Some(&b'-')
        && text.as_bytes().get(7) == Some(&b'-')
        && text.as_bytes().get(10) == Some(&b'T')
    {
        Some(text.to_string())
    } else {
        None
    }
}

fn valid_source(value: Option<&str>) -> Option<String> {
    let value = value?;
    SOURCES
        .contains(&value)
        .then(|| value.to_string())
}

fn usable_ast(value: &Value) -> bool {
    value.is_object()
        && (value.get("children").is_some()
            || value.get("type").and_then(Value::as_str) == Some("math"))
}

fn build_slide_equation(
    engine: &Engine,
    legacy: &LegacySlideEquation,
) -> std::result::Result<PptxEquation, String> {
    let mut source = "legacy-omml".to_string();
    let ast: Value;
    let payload = legacy.payload.as_ref();
    match legacy.anchor {
        SlideAnchorKind::Omml => {
            let omml = legacy
                .omml
                .as_deref()
                .ok_or_else(|| "slide equation has no OMML text".to_string())?;
            ast = engine.omml_to_ast(omml).map_err(|error| error.message)?;
        }
        SlideAnchorKind::Picture | SlideAnchorKind::Mtef => {
            let mut resolved: Option<Value> = None;
            if let Some(omml) = legacy.legacy_omml.as_deref() {
                if let Ok(value) = engine.omml_to_ast(omml) {
                    resolved = Some(value);
                    source = "legacy-omml".to_string();
                }
            }
            if resolved.is_none() {
                if let Some(stored) = legacy.ast.as_ref().filter(|v| usable_ast(v)) {
                    resolved = Some(stored.clone());
                    source = if legacy.anchor == SlideAnchorKind::Mtef {
                        "import".to_string()
                    } else {
                        "powerpoint".to_string()
                    };
                }
            }
            if resolved.is_none() {
                if let Some(latex) = legacy.latex.as_deref() {
                    if let Ok(value) = engine.parse_latex(latex) {
                        resolved = Some(value);
                        source = if legacy.anchor == SlideAnchorKind::Mtef {
                            "import".to_string()
                        } else {
                            "powerpoint".to_string()
                        };
                    }
                }
            }
            if resolved.is_none() {
                if let Some(latex) = payload
                    .and_then(|p| p.get("latex"))
                    .and_then(Value::as_str)
                {
                    if let Ok(value) = engine.parse_latex(latex) {
                        resolved = Some(value);
                        source = if legacy.anchor == SlideAnchorKind::Mtef {
                            "import".to_string()
                        } else {
                            "powerpoint".to_string()
                        };
                    }
                }
            }
            ast = resolved.ok_or_else(|| "stored equation has no readable content".to_string())?;
            if let Some(existing) = payload
                .and_then(|p| p.get("source"))
                .and_then(Value::as_str)
            {
                if let Some(source_value) = valid_source(Some(existing)) {
                    source = source_value;
                }
            }
        }
    }

    let identity = EquationIdentity {
        id: legacy.equation_id.clone().or_else(|| {
            payload
                .and_then(|p| p.get("id"))
                .and_then(Value::as_str)
                .map(str::to_string)
        }),
        rev: payload
            .and_then(|p| p.get("rev"))
            .and_then(Value::as_u64)
            .map(|v| v.max(1) as u32),
        created: valid_timestamp(payload.and_then(|p| p.get("created"))),
        updated: valid_timestamp(payload.and_then(|p| p.get("updated"))),
        source: Some(source.clone()),
        number_value: legacy.number.map(|n| n as i64),
    };

    let request = EquationRequest {
        ast: Some(ast),
        source: source.clone(),
        numbered: legacy.numbered,
        inline: !legacy.display,
        ..EquationRequest::default()
    };
    let font_pt = legacy.font_pt.unwrap_or(DEFAULT_FONT_PT);
    let dpi = DEFAULT_DPI;
    let built = build_equation_with_identity(
        engine,
        &request,
        font_pt,
        dpi,
        DEFAULT_COLOR,
        &identity,
    )
    .map_err(|error| error.message)?;

    let options = PictureOptions {
        font_size_pt: font_pt,
        dpi: dpi as f64,
        color: DEFAULT_COLOR.to_string(),
        payload: Some(built.payload_json.clone()),
        sizes: None,
        spacing: None,
    };
    let picture = render_picture(engine.inner(), &built.ast, &options)
        .map_err(|error| format!("picture: {error}"))?;
    let mut equation = PptxEquation::new(
        built.id.clone(),
        built.latex.clone(),
        built.payload_json.clone(),
        PptxPicture::new(PptxFormat::Emf, picture.emf.clone()),
        picture.width_pt,
        picture.height_pt,
        picture.depth_pt,
    );
    if legacy.numbered {
        equation = equation.numbered();
    }
    Ok(equation)
}

/// Convert the equations of a `.pptx` presentation to Formularly own objects.
pub fn convert_to_own(input: &str, out: Option<&str>, engine: &Engine) -> CliResult<Value> {
    let bytes = std::fs::read(input)
        .map_err(|error| CliError::failure(format!("cannot read {input}: {error}")))?;
    let mut deck = PptxDeck::open(&bytes)
        .map_err(|error| CliError::failure(format!("convert: {input}: {error}")))?;
    let mut warnings: Vec<String> = Vec::new();
    let mtef = crate::convert::mtef_payloads(&bytes, engine);
    let results = deck
        .convert_legacy_equations_with_mtef(&mtef, |legacy| {
            match build_slide_equation(engine, legacy) {
                Ok(equation) => Ok(Some(equation)),
                Err(error) => {
                    let label = legacy
                        .equation_id
                        .clone()
                        .unwrap_or_else(|| format!("slide {} equation {}", legacy.slide + 1, legacy.index));
                    warnings.push(format!("{label}: {error}"));
                    Ok(None)
                }
            }
        })
        .map_err(|error| CliError::failure(format!("convert: {error}")))?;
    let converted_bytes = deck
        .save()
        .map_err(|error| CliError::failure(format!("convert: {error}")))?;
    let out_path = out
        .map(str::to_string)
        .unwrap_or_else(|| default_out(input, "own"));
    write_bytes(&out_path, &converted_bytes)?;
    let validation = validate_package(&converted_bytes, "pptx")?;
    let ok = validation
        .get("ok")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let equations: Vec<Value> = results
        .iter()
        .map(|item| {
            json!({
                "id": item.id,
                "latex": item.latex,
                "source": match item.anchor {
                    SlideAnchorKind::Omml => "legacy-omml",
                    SlideAnchorKind::Picture => "picture-anchor",
                    SlideAnchorKind::Mtef => "mtef",
                },
                "slide": item.slide + 1,
                "numbered": item.numbered,
                "number": item.number_text,
                "x_emu": item.x_emu,
                "y_emu": item.y_emu,
                "width_emu": item.width_emu,
                "height_emu": item.height_emu,
                "ole_part": item.ole_part,
                "media_part": item.media_part,
            })
        })
        .collect();
    Ok(json!({
        "ok": ok,
        "action": "to-own",
        "input": input,
        "out": out_path,
        "format": "pptx",
        "converted": results.len(),
        "equations": equations,
        "warnings": warnings,
        "bytes": converted_bytes.len(),
        "validation": validation,
    }))
}
