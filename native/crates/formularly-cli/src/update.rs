//! `formularly update` — edit an existing Formularly equation inside a
//! `.docx` or `.pptx` document.
//!
//! The equation keeps its identifier, kind, numbering, position and
//! relationships; the revision increases, the sealed payload in the embedded
//! object and equation store is rewritten, and the vector picture is drawn
//! again at the equation's font size and colour.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::engine::{Engine, DEFAULT_COLOR, DEFAULT_DPI};
use crate::payload::canonical_json;
use formularly_ooxml::docx::{replace_equation_in_place, EquationPicture, OwnEquation};
use formularly_ooxml::pptx::{Picture as PptxPicture, PictureFormat as PptxFormat, PptxDeck, PptxEquation};
use formularly_ooxml::scan::scan_package;
use formularly_picture::{render_picture, PictureOptions};
use serde_json::{json, Value};

pub const UPDATE_HELP: &str = "\
Update an existing Formularly equation in a Word or PowerPoint document.

Usage:
  formularly update <file.docx|pptx> --id ID --latex TEX [--out FILE]
  formularly update <file.docx|pptx> --id ID --input FILE [--out FILE]

Options:
  --id ID        equation identifier (eq_ followed by 12 characters)
  --latex TEX    new LaTeX for the equation
  --input FILE   read the new LaTeX or equation AST from FILE (- for stdin)
  --out FILE     output document (default: <name>.updated.<ext>)
  --in-place     overwrite the input document
  --json         print the result as JSON
";

fn write_bytes(path: &str, bytes: &[u8]) -> CliResult<()> {
    if let Some(parent) = std::path::Path::new(path).parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent)
                .map_err(|error| CliError::failure(format!("cannot create {}: {error}", parent.display())))?;
        }
    }
    std::fs::write(path, bytes).map_err(|error| CliError::failure(format!("cannot write {path}: {error}")))
}

fn read_input(path: &str) -> CliResult<String> {
    if path == "-" {
        let mut text = String::new();
        std::io::Read::read_to_string(&mut std::io::stdin(), &mut text)
            .map_err(|error| CliError::failure(format!("cannot read standard input: {error}")))?;
        return Ok(text);
    }
    std::fs::read_to_string(path).map_err(|error| CliError::failure(format!("cannot read {path}: {error}")))
}

/// Read the equation's presentation settings from its stored payload.
fn presentation(payload: &Value) -> (f64, String, u32) {
    let style = payload.get("style").cloned().unwrap_or(Value::Null);
    let render = payload.get("render").cloned().unwrap_or(Value::Null);
    let size = style
        .get("fontSize")
        .or_else(|| style.get("size_pt"))
        .or_else(|| render.get("font_size_pt"))
        .and_then(Value::as_f64)
        .filter(|value| *value > 0.0 && *value <= 144.0)
        .unwrap_or(12.0);
    let color = style
        .get("color")
        .or_else(|| render.get("color"))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .unwrap_or(DEFAULT_COLOR)
        .to_string();
    let dpi = render
        .get("dpi")
        .and_then(Value::as_u64)
        .filter(|value| *value > 0)
        .unwrap_or(DEFAULT_DPI as u64) as u32;
    (size, color, dpi)
}

/// Update one equation in a document package.
///
/// `id` names the equation; `new_input` is LaTeX text or an equation AST in
/// JSON form.  Returns the rewritten package bytes and a report.
pub fn update_document_bytes(
    bytes: &[u8],
    id: &str,
    new_input: &str,
    engine: &Engine,
) -> CliResult<(Vec<u8>, Value)> {
    if id.trim().is_empty() {
        return Err(CliError::usage("update: --id needs an equation identifier"));
    }
    if new_input.trim().is_empty() {
        return Err(CliError::usage("update: provide the new LaTeX or AST with --latex or --input"));
    }
    let report = scan_package(bytes)
        .map_err(|error| CliError::failure(format!("cannot read document: {error}")))?;
    let format = report.format.clone();
    if format != "docx" && format != "pptx" {
        return Err(CliError::usage(format!(
            "update: document format {format} has no Formularly equation objects"
        )));
    }
    let existing = report
        .own
        .iter()
        .find(|entry| {
            entry.eq_id.as_deref() == Some(id)
                || entry
                    .payload
                    .as_ref()
                    .and_then(|payload| payload.get("id"))
                    .and_then(Value::as_str)
                    == Some(id)
        })
        .ok_or_else(|| CliError::failure(format!("update: equation {id} was not found in the document")))?;
    let existing_payload = match (&existing.payload, &existing.canonical_payload) {
        (Some(payload), _) if payload.is_object() => payload.clone(),
        (_, Some(text)) => serde_json::from_str::<Value>(text)
            .map_err(|error| CliError::failure(format!("cannot read stored payload: {error}")))?,
        _ => return Err(CliError::failure(format!("update: equation {id} carries no payload"))),
    };
    let existing_json = canonical_json(&existing_payload);
    let previous_latex = existing_payload
        .get("latex")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let kind = existing_payload
        .get("kind")
        .and_then(Value::as_str)
        .unwrap_or("display")
        .to_string();
    let (size, color, dpi) = presentation(&existing_payload);

    // LaTeX text is passed straight to the engine; JSON input is parsed as an
    // AST when it looks like an object.
    let trimmed = new_input.trim();
    let ast_input = if trimmed.starts_with('{') || trimmed.starts_with('[') {
        let value: Value = serde_json::from_str(trimmed)
            .map_err(|error| CliError::usage(format!("update: invalid equation JSON: {error}")))?;
        if value.get("type").and_then(Value::as_str) == Some("math") {
            value.to_string()
        } else if let Some(ast) = value.get("ast").filter(|ast| ast.is_object()) {
            ast.to_string()
        } else if let Some(latex) = value.get("latex").and_then(Value::as_str) {
            latex.to_string()
        } else {
            return Err(CliError::usage(
                "update: equation JSON needs an ast or latex field",
            ));
        }
    } else {
        trimmed.to_string()
    };
    let options = json!({
        "force": true,
        "font_size_pt": size,
        "color": color,
        "dpi": dpi,
    });
    let updated = engine
        .inner()
        .update_equation_object(&existing_json, &ast_input, &options)
        .map_err(|error| CliError::failure(format!("update: {error}")))?;
    let payload = updated.object.clone();
    let canonical = updated.canonical.clone();
    let ast = payload.get("ast").cloned().unwrap_or(Value::Null);
    let latex = payload
        .get("latex")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let rev = payload.get("rev").and_then(Value::as_i64).unwrap_or(1);
    let (size, color, dpi) = presentation(&payload);
    let picture = render_picture(
        engine.inner(),
        &ast,
        &PictureOptions {
            font_size_pt: size,
            dpi: dpi as f64,
            color: color.clone(),
            payload: Some(canonical.clone()),
        sizes: None,
        spacing: None,
    },
    )
    .map_err(|error| CliError::failure(format!("update: picture: {error}")))?;

    let new_bytes = if format == "docx" {
        let equation = OwnEquation::from_json(&canonical, EquationPicture::emf(picture.emf.clone()))
            .map_err(|error| CliError::failure(format!("update: equation object: {error}")))?;
        replace_equation_in_place(bytes, &equation)
            .map_err(|error| CliError::failure(format!("update: {error}")))?
    } else {
        let mut deck = PptxDeck::open(bytes)
            .map_err(|error| CliError::failure(format!("update: cannot open presentation: {error}")))?;
        let was_numbered = existing.numbered
            || payload.get("numbering").map(|value| !value.is_null()).unwrap_or(false);
        let mut equation = PptxEquation::new(
            id.to_string(),
            latex.clone(),
            canonical.clone(),
            PptxPicture::new(PptxFormat::Emf, picture.emf.clone()),
            picture.width_pt,
            picture.height_pt,
            picture.depth_pt,
        );
        if was_numbered {
            equation = equation.numbered();
        }
        deck.update_equation(id, equation)
            .map_err(|error| CliError::failure(format!("update: {error}")))?;
        deck.save()
            .map_err(|error| CliError::failure(format!("update: cannot save presentation: {error}")))?
    };

    let validation = crate::packages::validate_package(&new_bytes, &format)?;
    let report = json!({
        "ok": validation.get("ok").and_then(Value::as_bool).unwrap_or(false),
        "format": format,
        "id": id,
        "kind": kind,
        "rev": rev,
        "previous_latex": previous_latex,
        "latex": latex,
        "bytes": new_bytes.len(),
        "validation": validation,
    });
    Ok((new_bytes, report))
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{UPDATE_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("update", args);
    let id = reader.value(&["--id"])?.unwrap_or_default();
    let latex = reader.value(&["--latex"])?;
    let input = reader.value(&["--input"])?;
    let out = reader.value(&["--out", "-o"])?;
    let in_place = reader.flag(&["--in-place"])?;
    let _json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let file = positionals
        .first()
        .ok_or_else(|| CliError::usage("update: provide a document file"))?;
    if latex.is_some() && input.is_some() {
        return Err(CliError::usage("update: pass either --latex or --input, not both"));
    }
    let new_input = match (latex, input) {
        (Some(text), _) => text,
        (_, Some(path)) => read_input(&path)?,
        _ => return Err(CliError::usage("update: provide the new LaTeX with --latex or --input")),
    };
    let bytes = std::fs::read(file)
        .map_err(|error| CliError::failure(format!("cannot read {file}: {error}")))?;
    let engine = Engine::new()?;
    let (updated_bytes, report) = update_document_bytes(&bytes, &id, &new_input, &engine)?;
    let destination = if in_place {
        file.clone()
    } else if let Some(path) = out {
        path
    } else {
        let path = std::path::Path::new(file);
        let stem = path.file_stem().and_then(|value| value.to_str()).unwrap_or("document");
        let extension = path.extension().and_then(|value| value.to_str()).unwrap_or("docx");
        let name = format!("{stem}.updated.{extension}");
        match path.parent() {
            Some(parent) if !parent.as_os_str().is_empty() => {
                parent.join(name).to_string_lossy().to_string()
            }
            _ => name,
        }
    };
    write_bytes(&destination, &updated_bytes)?;
    let mut report = report;
    if let Some(object) = report.as_object_mut() {
        object.insert("file".to_string(), json!(destination));
    }
    println!(
        "{}",
        serde_json::to_string_pretty(&report).unwrap_or_else(|_| "{}".to_string())
    );
    let ok = report.get("ok").and_then(Value::as_bool).unwrap_or(false);
    Ok(if ok { 0 } else { 1 })
}
