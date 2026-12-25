//! `formularly format` — apply presentation settings to every Formularly
//! equation in a `.docx` or `.pptx` document.
//!
//! Each own equation (an embedded `Formularly.Equation` object with an EMF
//! picture) is rebuilt with the requested font size and colour, its sealed
//! payload is updated through the embedded maths engine, a fresh EMF picture
//! is drawn and the package is rewritten in place.  Identifiers, numbering,
//! positions and relationships are preserved.

use std::collections::HashSet;

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::engine::{Engine, DEFAULT_COLOR, DEFAULT_DPI};
use crate::payload::canonical_json;
use formularly_ooxml::docx::{replace_equation_in_place, EquationPicture, OwnEquation};
use formularly_ooxml::pptx::{
    Picture as PptxPicture, PictureFormat as PptxFormat, PptxDeck, PptxEquation,
};
use formularly_ooxml::scan::{scan_package, OwnEquation as ScannedEquation};
use formularly_picture::{render_picture, PictureOptions};
use serde_json::{json, Value};

pub const FORMAT_HELP: &str = "\
Format every Formularly equation in a Word or PowerPoint document.

Usage:
  formularly format <file.docx|pptx> [--size PT] [--color HEX] [--regenerate] [--out FILE]

Options:
  --size PT        equation font size in points (default: keep existing)
  --color HEX      equation colour as #rgb or #rrggbb (default: keep existing)
  --regenerate     redraw each equation picture with its existing settings
  --out FILE       output document (default: <name>.formatted.<ext>)
  --in-place       overwrite the input document
  --quiet          do not print the JSON report
  --json           print the result as JSON
";

/// Presentation settings applied to every own equation in a document.
#[derive(Debug, Clone, Default)]
pub struct FormatOptions {
    /// New font size in points; `None` keeps the stored size.
    pub size_pt: Option<f64>,
    /// New colour as a hex string; `None` keeps the stored colour.
    pub color: Option<String>,
    /// Redraw every picture with its stored presentation settings.
    pub regenerate: bool,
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

/// Normalise a `#rgb`, `#rrggbb`, `rgb` or `rrggbb` colour to lowercase
/// `#rrggbb`.
fn normalize_color(value: &str) -> CliResult<String> {
    let trimmed = value.trim();
    if trimmed.is_empty() {
        return Err(CliError::usage("format: --color needs a hex colour"));
    }
    let hex = trimmed.strip_prefix('#').unwrap_or(trimmed);
    let valid = hex.chars().all(|ch| ch.is_ascii_hexdigit());
    if valid && hex.len() == 6 {
        return Ok(format!("#{}", hex.to_ascii_lowercase()));
    }
    if valid && hex.len() == 3 {
        let mut out = String::from("#");
        for ch in hex.chars() {
            let lower = ch.to_ascii_lowercase();
            out.push(lower);
            out.push(lower);
        }
        return Ok(out);
    }
    Err(CliError::usage(format!(
        "format: --color must be a hex colour such as #111827, got {value:?}"
    )))
}

fn validate_size(size: f64) -> CliResult<f64> {
    if !size.is_finite() || size <= 0.0 || size > 144.0 {
        return Err(CliError::usage(format!(
            "format: --size must be between 0 and 144 points, got {size}"
        )));
    }
    Ok(size)
}

/// Read the presentation settings from a stored payload.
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

/// Whether an own equation lives in a part the in-place writers can rewrite.
fn supported_entry(format: &str, entry: &ScannedEquation) -> bool {
    if format == "docx" {
        entry.part == "word/document.xml"
    } else {
        let part = entry.part.as_str();
        part.starts_with("ppt/slides/slide") && part.ends_with(".xml") && !part.contains("_rels")
    }
}

fn scanned_payload(entry: &ScannedEquation) -> CliResult<Value> {
    if let Some(payload) = &entry.payload {
        if payload.is_object() {
            return Ok(payload.clone());
        }
    }
    if let Some(text) = &entry.canonical_payload {
        if let Ok(value) = serde_json::from_str::<Value>(text) {
            if value.is_object() {
                return Ok(value);
            }
        }
    }
    Err(CliError::failure(format!(
        "format: equation {} carries no stored payload",
        entry.eq_id.as_deref().unwrap_or("(unknown)")
    )))
}

fn equation_id(entry: &ScannedEquation, payload: &Value) -> CliResult<String> {
    payload
        .get("id")
        .and_then(Value::as_str)
        .map(str::to_string)
        .or_else(|| entry.eq_id.clone())
        .filter(|id| !id.trim().is_empty())
        .ok_or_else(|| CliError::failure("format: an equation object has no identifier"))
}

fn formatted_entry(payload: &Value, id: &str) -> Value {
    let style = payload.get("style").cloned().unwrap_or(Value::Null);
    let render = payload.get("render").cloned().unwrap_or(Value::Null);
    let size = style
        .get("fontSize")
        .or_else(|| style.get("size_pt"))
        .or_else(|| render.get("font_size_pt"))
        .cloned()
        .unwrap_or_else(|| json!(12.0));
    let color = style
        .get("color")
        .or_else(|| render.get("color"))
        .cloned()
        .unwrap_or_else(|| json!(DEFAULT_COLOR));
    let rev = payload.get("rev").cloned().unwrap_or_else(|| json!(1));
    let width = render.get("width_pt").cloned().unwrap_or_else(|| json!(0.0));
    let height = render
        .get("height_pt")
        .cloned()
        .unwrap_or_else(|| json!(0.0));
    json!({
        "id": id,
        "size_pt": size,
        "color": color,
        "rev": rev,
        "width_pt": width,
        "height_pt": height,
    })
}

/// Rewrite every own equation in a Word or PowerPoint package.
///
/// Returns the rewritten package bytes and a report with the keys `ok`,
/// `format`, `formatted` and `validation`.
pub fn format_document_bytes(
    bytes: &[u8],
    options: &FormatOptions,
    engine: &Engine,
) -> CliResult<(Vec<u8>, Value)> {
    if let Some(size) = options.size_pt {
        validate_size(size)?;
    }
    let requested_color = match &options.color {
        Some(raw) => Some(normalize_color(raw)?),
        None => None,
    };
    let scan = scan_package(bytes)
        .map_err(|error| CliError::failure(format!("cannot read document: {error}")))?;
    let format = scan.format.clone();
    if format != "docx" && format != "pptx" {
        return Err(CliError::usage(format!(
            "format: document format {format} has no Formularly equation objects"
        )));
    }
    let mut seen: HashSet<String> = HashSet::new();
    let mut entries: Vec<&ScannedEquation> = Vec::new();
    for entry in &scan.own {
        if !supported_entry(&format, entry) {
            continue;
        }
        let payload = scanned_payload(entry)?;
        let id = equation_id(entry, &payload)?;
        if seen.insert(id) {
            entries.push(entry);
        }
    }
    if entries.is_empty() {
        let validation = crate::packages::validate_package(bytes, &format)?;
        let ok = validation.get("ok").and_then(Value::as_bool).unwrap_or(false);
        return Ok((
            bytes.to_vec(),
            json!({
                "ok": ok,
                "format": format,
                "formatted": [],
                "validation": validation,
            }),
        ));
    }

    let mut current_bytes = bytes.to_vec();
    let mut deck = if format == "pptx" {
        Some(PptxDeck::open(bytes).map_err(|error| {
            CliError::failure(format!("format: cannot open presentation: {error}"))
        })?)
    } else {
        None
    };
    let mut formatted: Vec<Value> = Vec::new();
    for entry in entries {
        let payload = scanned_payload(entry)?;
        let id = equation_id(entry, &payload)?;
        let existing_json = canonical_json(&payload);
        let ast = payload
            .get("ast")
            .cloned()
            .filter(|value| value.is_object())
            .ok_or_else(|| CliError::failure(format!("format: equation {id} has no AST")))?;
        let ast_json = canonical_json(&ast);
        let existing_latex = payload
            .get("latex")
            .and_then(Value::as_str)
            .map(str::to_string);
        let (existing_size, existing_color, dpi) = presentation(&payload);
        let size = options.size_pt.unwrap_or(existing_size);
        let color = requested_color
            .clone()
            .unwrap_or(existing_color);
        let mut update_options = serde_json::Map::new();
        update_options.insert("force".to_string(), json!(true));
        update_options.insert("font_size_pt".to_string(), json!(size));
        update_options.insert("color".to_string(), json!(color));
        update_options.insert("dpi".to_string(), json!(dpi));
        update_options.insert(
            "style".to_string(),
            json!({ "fontSize": size, "size_pt": size, "color": color }),
        );
        if let Some(latex) = &existing_latex {
            update_options.insert("latex".to_string(), json!(latex));
        }
        let updated = engine
            .inner()
            .update_equation_object(&existing_json, &ast_json, &Value::Object(update_options))
            .map_err(|error| CliError::failure(format!("format: {id}: {error}")))?;
        let updated_payload = updated.object;
        let canonical = updated.canonical;
        let updated_ast = updated_payload.get("ast").cloned().unwrap_or(Value::Null);
        let latex = updated_payload
            .get("latex")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let (new_size, new_color, new_dpi) = presentation(&updated_payload);
        let picture = render_picture(
            engine.inner(),
            &updated_ast,
            &PictureOptions {
                font_size_pt: new_size,
                dpi: new_dpi as f64,
                color: new_color.clone(),
                payload: Some(canonical.clone()),
        sizes: None,
        spacing: None,
    },
        )
        .map_err(|error| CliError::failure(format!("format: {id}: picture: {error}")))?;
        let numbered = entry.numbered
            || updated_payload
                .get("numbering")
                .map(|value| !value.is_null())
                .unwrap_or(false);
        match format.as_str() {
            "docx" => {
                let equation =
                    OwnEquation::from_json(&canonical, EquationPicture::emf(picture.emf.clone()))
                        .map_err(|error| {
                            CliError::failure(format!("format: {id}: equation object: {error}"))
                        })?;
                current_bytes = replace_equation_in_place(&current_bytes, &equation)
                    .map_err(|error| CliError::failure(format!("format: {id}: {error}")))?;
            }
            "pptx" => {
                let presentation = deck
                    .as_mut()
                    .ok_or_else(|| CliError::failure("format: presentation was not opened"))?;
                let mut equation = PptxEquation::new(
                    id.clone(),
                    latex.clone(),
                    canonical.clone(),
                    PptxPicture::new(PptxFormat::Emf, picture.emf.clone()),
                    picture.width_pt,
                    picture.height_pt,
                    picture.depth_pt,
                );
                if numbered {
                    equation = equation.numbered();
                }
                presentation
                    .update_equation(&id, equation)
                    .map_err(|error| CliError::failure(format!("format: {id}: {error}")))?;
            }
            _ => unreachable!(),
        }
        formatted.push(formatted_entry(&updated_payload, &id));
    }
    let new_bytes = match deck {
        Some(deck) => deck.save().map_err(|error| {
            CliError::failure(format!("format: cannot save presentation: {error}"))
        })?,
        None => current_bytes,
    };
    let validation = crate::packages::validate_package(&new_bytes, &format)?;
    let ok = validation.get("ok").and_then(Value::as_bool).unwrap_or(false);
    Ok((
        new_bytes,
        json!({
            "ok": ok,
            "format": format,
            "formatted": formatted,
            "validation": validation,
        }),
    ))
}

fn default_output(file: &str) -> String {
    let path = std::path::Path::new(file);
    let stem = path
        .file_stem()
        .and_then(|value| value.to_str())
        .unwrap_or("document");
    let extension = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or("docx");
    let name = format!("{stem}.formatted.{extension}");
    match path.parent() {
        Some(parent) if !parent.as_os_str().is_empty() => {
            parent.join(name).to_string_lossy().to_string()
        }
        _ => name,
    }
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{FORMAT_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("format", args);
    let size = match reader.value(&["--size", "--fontsize", "--font-size"])? {
        Some(raw) => {
            let value = raw.parse::<f64>().map_err(|_| {
                CliError::usage(format!("format: --size must be a number, got {raw:?}"))
            })?;
            Some(validate_size(value)?)
        }
        None => None,
    };
    let color = match reader.value(&["--color"])? {
        Some(raw) => Some(normalize_color(&raw)?),
        None => None,
    };
    let regenerate = reader.flag(&["--regenerate"])?;
    let out = reader.value(&["--out", "-o"])?;
    let in_place = reader.flag(&["--in-place"])?;
    let _json = reader.flag(&["--json"])?;
    let quiet = reader.flag(&["--quiet"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let file = positionals
        .first()
        .ok_or_else(|| CliError::usage("format: provide a document file"))?;
    if positionals.len() > 1 {
        return Err(CliError::usage(format!(
            "format: unexpected argument: {}",
            positionals[1]
        )));
    }
    if in_place && out.is_some() {
        return Err(CliError::usage(
            "format: pass either --out or --in-place, not both",
        ));
    }
    let bytes = std::fs::read(file)
        .map_err(|error| CliError::failure(format!("cannot read {file}: {error}")))?;
    let engine = Engine::new()?;
    let options = FormatOptions {
        size_pt: size,
        color,
        regenerate,
    };
    let (new_bytes, mut report) = format_document_bytes(&bytes, &options, &engine)?;
    let destination = if in_place {
        file.clone()
    } else if let Some(path) = out {
        path
    } else {
        default_output(file)
    };
    write_bytes(&destination, &new_bytes)?;
    if let Some(object) = report.as_object_mut() {
        object.insert("file".to_string(), json!(destination));
    }
    if !quiet {
        println!(
            "{}",
            serde_json::to_string_pretty(&report).unwrap_or_else(|_| "{}".to_string())
        );
    }
    let ok = report.get("ok").and_then(Value::as_bool).unwrap_or(false);
    Ok(if ok { 0 } else { 1 })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn colours_normalise_to_lowercase_hex() {
        assert_eq!(normalize_color("#ABCDEF").unwrap(), "#abcdef");
        assert_eq!(normalize_color("abc").unwrap(), "#aabbcc");
        assert_eq!(normalize_color("112233").unwrap(), "#112233");
        assert!(normalize_color("").is_err());
        assert!(normalize_color("#12345").is_err());
        assert!(normalize_color("not-a-colour").is_err());
    }

    #[test]
    fn presentation_reads_style_then_render() {
        let payload = json!({
            "style": { "size_pt": 18.0, "color": "#ff0000" },
            "render": { "font_size_pt": 12.0, "dpi": 600, "color": "#000000" }
        });
        assert_eq!(presentation(&payload), (18.0, "#ff0000".to_string(), 600));
        let fallback =
            json!({ "render": { "font_size_pt": 15.0, "dpi": 300, "color": "#123456" } });
        assert_eq!(presentation(&fallback), (15.0, "#123456".to_string(), 300));
    }

    #[test]
    fn default_output_name_uses_formatted_suffix() {
        let input = std::path::Path::new("dir").join("equation.docx");
        let expected = std::path::Path::new("dir").join("equation.formatted.docx");
        assert_eq!(
            default_output(input.to_str().unwrap()),
            expected.to_string_lossy()
        );
        assert_eq!(default_output("slides.pptx"), "slides.formatted.pptx");
    }
}
