//! `formularly export` — write an equation to a document or picture format.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::engine::{Engine, DEFAULT_COLOR, DEFAULT_DPI};
use crate::packages::{
    build_docx, build_odt, build_pptx, validate_package, ExportEquation,
};
use crate::payload::{build_equation, resolve_equation, BuiltEquation, EquationRequest};
use serde_json::{json, Value};
use std::io::Read;

pub const EXPORT_HELP: &str = "\
Export an equation to a document, picture or LaTeX.

Usage:
  formularly export --format <docx|pptx|odt|svg|png|latex> --input FILE [--out FILE]
  formularly export --format docx --latex \"x^2\" --out equation.docx

Options:
  --format FMT        docx, pptx, odt, svg, png or latex (default: docx)
  --latex TEX         equation LaTeX; repeat to add several equations
  --input FILE        .tex/.latex text file, .eqe/.json equation, or - for stdin
  --ast-file FILE     JSON equation AST (or {latex, ast} object / list)
  --out FILE          output file (required for binary formats; '-' writes to stdout)
  --title TEXT        document title (default: Equation)
  --description TEXT  description paragraph stored with the document
  --numbered          number the equations
  --fontsize N        equation font size in points (default: 12 for documents, 24 for pictures)
  --dpi N             picture resolution (default: 300)
  --color HEX         equation colour (default: #111827)
  --picture FMT       document picture carrier: emf, wmf or png (default: emf)
  --word-equations    write Word equations (OMML) instead of Formularly's own objects
  --json              print the result as JSON even for text formats
";

fn parse_equation_input(name: &str, text: &str, requests: &mut Vec<EquationRequest>) -> CliResult<()> {
    let lower = name.to_ascii_lowercase();
    let is_json = lower.ends_with(".json") || lower.ends_with(".eqe") || text.trim_start().starts_with('{') || text.trim_start().starts_with('[');
    if !is_json {
        if text.trim().is_empty() {
            return Err(CliError::usage(format!("{name}: the equation file is empty")));
        }
        requests.push(EquationRequest {
            latex: Some(text.to_string()),
            title: String::new(),
            description: String::new(),
            numbered: false,
            inline: false,
            source: "import".to_string(),
            ast: None,
        });
        return Ok(());
    }
    let value: Value = serde_json::from_str(text)
        .map_err(|error| CliError::usage(format!("{name}: invalid equation JSON: {error}")))?;
    let items: Vec<Value> = match value {
        Value::Array(items) => items,
        Value::Object(ref object) if object.get("equations").map(Value::is_array).unwrap_or(false) => {
            object["equations"].as_array().cloned().unwrap_or_default()
        }
        other => vec![other],
    };
    for item in items {
        match item {
            Value::String(latex) => requests.push(EquationRequest {
                latex: Some(latex),
                ..EquationRequest::default()
            }),
            Value::Object(object) => {
                let ast = object.get("ast").filter(|value| value.is_object()).cloned();
                let latex = object
                    .get("latex")
                    .and_then(Value::as_str)
                    .map(str::to_string)
                    .or_else(|| {
                        if object.get("type").and_then(Value::as_str) == Some("math")
                            || object.get("children").is_some()
                        {
                            None
                        } else {
                            object.get("equation").and_then(Value::as_str).map(str::to_string)
                        }
                    });
                let direct_ast = if ast.is_none()
                    && (object.get("type").and_then(Value::as_str) == Some("math")
                        || object.get("children").is_some())
                {
                    Some(Value::Object(object.clone()))
                } else {
                    None
                };
                let title = object
                    .get("title")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                let description = object
                    .get("description")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                requests.push(EquationRequest {
                    latex,
                    ast: ast.or(direct_ast),
                    title,
                    description,
                    numbered: object.get("numbered").and_then(Value::as_bool).unwrap_or(false),
                    inline: object.get("inline").and_then(Value::as_bool).unwrap_or(false)
                        || object.get("kind").and_then(Value::as_str) == Some("inline"),
                    source: object
                        .get("source")
                        .and_then(Value::as_str)
                        .unwrap_or("import")
                        .to_string(),
                });
            }
            _ => return Err(CliError::usage(format!("{name}: unsupported equation entry"))),
        }
    }
    Ok(())
}

fn read_input(path: &str) -> CliResult<String> {
    if path == "-" {
        let mut text = String::new();
        std::io::stdin()
            .read_to_string(&mut text)
            .map_err(|error| CliError::failure(format!("cannot read standard input: {error}")))?;
        return Ok(text);
    }
    std::fs::read_to_string(path).map_err(|error| CliError::failure(format!("cannot read {path}: {error}")))
}

fn write_output(path: &str, data: &[u8]) -> CliResult<()> {
    if let Some(parent) = std::path::Path::new(path).parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent)
                .map_err(|error| CliError::failure(format!("cannot create {}: {error}", parent.display())))?;
        }
    }
    std::fs::write(path, data).map_err(|error| CliError::failure(format!("cannot write {path}: {error}")))
}

fn print_json(value: &Value) {
    println!("{}", serde_json::to_string_pretty(value).unwrap_or_else(|_| "{}".to_string()));
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{EXPORT_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("export", args);
    let format = reader.value(&["--format", "-f"])?.unwrap_or_else(|| "docx".to_string());
    let format = format.to_ascii_lowercase();
    if !matches!(format.as_str(), "docx" | "pptx" | "odt" | "svg" | "png" | "latex") {
        return Err(CliError::usage(format!(
            "export: unsupported format: {format} (expected docx, pptx, odt, svg, png or latex)"
        )));
    }
    let latex_inputs = reader.values(&["--latex"])?;
    let inputs = reader.values(&["--input"])?;
    let ast_files = reader.values(&["--ast-file"])?;
    let out = reader.value(&["--out", "-o"])?;
    let title = reader.value(&["--title"])?.unwrap_or_else(|| "Equation".to_string());
    let description = reader.value(&["--description"])?.unwrap_or_default();
    let numbered = reader.flag(&["--numbered"])?;
    let word_equations = reader.flag(&["--word-equations"])?;
    let json_output = reader.flag(&["--json"])?;
    let transparent = reader.flag(&["--transparent"])?;
    let fontsize = match reader.value(&["--fontsize", "--font-size"])? {
        Some(value) => Some(
            value
                .parse::<f64>()
                .map_err(|_| CliError::usage(format!("export: --fontsize must be a number, got {value:?}")))?,
        ),
        None => None,
    };
    let dpi = match reader.value(&["--dpi"])? {
        Some(value) => Some(
            value
                .parse::<u32>()
                .map_err(|_| CliError::usage(format!("export: --dpi must be a whole number, got {value:?}")))?,
        ),
        None => None,
    };
    let color = reader.value(&["--color"])?.unwrap_or_else(|| DEFAULT_COLOR.to_string());
    let picture_format = match reader.value(&["--picture"])? {
        Some(value) => crate::owndocs::ExportPictureFormat::parse(&value).ok_or_else(|| {
            CliError::usage(format!(
                "export: --picture must be emf, wmf or png, got {value:?}"
            ))
        })?,
        None => crate::owndocs::ExportPictureFormat::Emf,
    };
    let positionals = reader.positionals()?;
    if !positionals.is_empty() {
        return Err(CliError::usage(format!(
            "export: unexpected argument: {}",
            positionals[0]
        )));
    }
    reader.finish()?;

    let mut requests: Vec<EquationRequest> = Vec::new();
    for latex in latex_inputs {
        requests.push(EquationRequest {
            latex: Some(latex),
            numbered,
            source: "import".to_string(),
            ..EquationRequest::default()
        });
    }
    for path in inputs {
        let text = read_input(&path)?;
        parse_equation_input(&path, &text, &mut requests)?;
    }
    for path in ast_files {
        let text = read_input(&path)?;
        parse_equation_input(&path, &text, &mut requests)?;
    }
    if requests.is_empty() {
        return Err(CliError::usage("export: provide an equation with --latex, --input or --ast-file"));
    }
    if matches!(format.as_str(), "svg" | "png" | "latex") && requests.len() > 1 {
        return Err(CliError::usage(format!(
            "export: {format} output writes one equation; pass a single --latex or use docx/pptx/odt"
        )));
    }

    let engine = Engine::new()?;
    let result = match format.as_str() {
        "latex" => {
            let (_, latex) = resolve_equation(&engine, &requests[0])?;
            match &out {
                Some(path) if path != "-" => {
                    write_output(path, latex.as_bytes())?;
                    json!({ "ok": true, "out": path, "format": "latex", "latex": latex, "count": 1 })
                }
                _ => {
                    println!("{latex}");
                    return Ok(0);
                }
            }
        }
        "svg" => {
            let request = &requests[0];
            let (ast, latex) = resolve_equation(&engine, request)?;
            let px = fontsize.unwrap_or(24.0);
            let rendered = engine.render_for_document(&ast, px, 72, &color)?;
            let built = build_equation(&engine, request, px, 72, &color)?;
            let _ = (&ast, &latex);
            let svg = built.svg.clone();
            match &out {
                Some(path) if path != "-" => {
                    write_output(path, svg.as_bytes())?;
                    json!({
                        "ok": true, "out": path, "format": "svg",
                        "equations": [{ "id": built.id, "latex": built.latex, "rev": built.rev }],
                        "count": 1,
                        "width_px": rendered.metrics.width_px,
                        "height_px": rendered.metrics.height_px,
                    })
                }
                _ => {
                    print!("{svg}");
                    return Ok(0);
                }
            }
        }
        "png" => {
            let request = &requests[0];
            let px = fontsize.unwrap_or(24.0);
            let dpi = dpi.unwrap_or(DEFAULT_DPI);
            let built = build_equation(&engine, request, px, dpi, &color)?;
            let png = if transparent {
                let rendered = engine.render_for_document(&built.ast, px, dpi, &color)?;
                crate::packages::png_with_payload(
                    &crate::engine::rasterize_svg(&rendered.svg, 1.0, None)?.0,
                    &built.payload_json,
                    &built.metrics,
                )?
            } else {
                built.png.clone()
            };
            let path = out.clone().unwrap_or_else(|| "equation.png".to_string());
            if path == "-" {
                use std::io::Write;
                std::io::stdout()
                    .write_all(&png)
                    .map_err(|error| CliError::failure(format!("cannot write standard output: {error}")))?;
                return Ok(0);
            }
            write_output(&path, &png)?;
            json!({
                "ok": true, "out": path, "format": "png",
                "equations": [{ "id": built.id, "latex": built.latex, "rev": built.rev }],
                "count": 1,
                "width_px": built.metrics.width_px,
                "height_px": built.metrics.height_px,
                "width_pt": built.metrics.width_pt,
                "height_pt": built.metrics.height_pt,
            })
        }
        "docx" | "pptx" | "odt" => {
            let font_pt = fontsize.unwrap_or(12.0);
            let resolution = dpi.unwrap_or(DEFAULT_DPI);
            let mut prepared = Vec::new();
            for request in &requests {
                let mut effective = request.clone();
                if effective.title.is_empty() {
                    effective.title = String::new();
                }
                if effective.description.is_empty() && !description.is_empty() {
                    effective.description = description.clone();
                }
                if effective.numbered || numbered {
                    effective.numbered = true;
                }
                let built = build_equation(&engine, &effective, font_pt, resolution, &color)?;
                let word_xml = if word_equations {
                    Some(engine.ast_to_omml(&built.ast, !effective.inline)?)
                } else {
                    None
                };
                prepared.push(ExportEquation { built, word_xml });
            }
            let built_list: Vec<BuiltEquation> = prepared.iter().map(|item| item.built.clone()).collect();
            let bytes = if word_equations {
                match format.as_str() {
                    "docx" => build_docx(&title, &description, &prepared, numbered)?,
                    "pptx" => build_pptx(&title, &description, &prepared, numbered)?,
                    _ => build_odt(&title, &description, &prepared)?,
                }
            } else {
                match format.as_str() {
                    "docx" => crate::owndocs::build_docx_with_format(&engine, &title, &description, &built_list, numbered, font_pt, resolution, &color, picture_format)?,
                    "pptx" => crate::owndocs::build_pptx_with_format(&engine, &title, &description, &built_list, numbered, font_pt, resolution, &color, picture_format)?,
                    _ => build_odt(&title, &description, &prepared)?,
                }
            };
            let validation = validate_package(&bytes, &format)?;
            let equations: Vec<Value> = prepared
                .iter()
                .map(|item| {
                    json!({
                        "id": item.built.id,
                        "latex": item.built.latex,
                        "rev": item.built.rev,
                        "numbered": item.built.payload.get("numbering").is_some(),
                    })
                })
                .collect();
            let path = out.clone().unwrap_or_else(|| format!("equation.{format}"));
            if path == "-" {
                use std::io::Write;
                std::io::stdout()
                    .write_all(&bytes)
                    .map_err(|error| CliError::failure(format!("cannot write standard output: {error}")))?;
                return Ok(0);
            }
            write_output(&path, &bytes)?;
            let ok = validation.get("ok").and_then(Value::as_bool).unwrap_or(false);
            let result = json!({
                "ok": ok,
                "out": path,
                "format": format,
                "equations": equations,
                "count": equations.len(),
                "bytes": bytes.len(),
                "picture": picture_format.as_str(),
                "word_equations": word_equations,
                "validation": validation,
            });
            print_json(&result);
            return Ok(if ok { 0 } else { 1 });
        }
        _ => unreachable!(),
    };
    if json_output || true {
        print_json(&result);
    }
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_latex_and_json_inputs() {
        let mut requests = Vec::new();
        parse_equation_input("eq.tex", r"\frac{1}{2}", &mut requests).unwrap();
        assert_eq!(requests.len(), 1);
        assert_eq!(requests[0].latex.as_deref(), Some(r"\frac{1}{2}"));
        parse_equation_input("eq.eqe", r#"{"format":"equation-editor","version":1,"latex":"x^2","title":"T"}"#, &mut requests).unwrap();
        assert_eq!(requests.len(), 2);
        assert_eq!(requests[1].latex.as_deref(), Some("x^2"));
        parse_equation_input("list.json", r#"[{"latex":"a"},{"latex":"b"}]"#, &mut requests).unwrap();
        assert_eq!(requests.len(), 4);
        parse_equation_input("ast.json", r#"{"type":"math","children":[]}"#, &mut requests).unwrap();
        assert!(requests[4].ast.is_some());
        assert!(parse_equation_input("bad.json", "{oops", &mut requests).is_err());
        let mut empty = Vec::new();
        assert!(parse_equation_input("empty.tex", "   ", &mut empty).is_err());
    }
}
