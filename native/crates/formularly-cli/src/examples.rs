//! `formularly examples` — write the bundled example documents.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::engine::{Engine, DEFAULT_COLOR, DEFAULT_DPI, DEFAULT_FONT_PT};
use crate::packages::{build_docx, build_odt, build_pptx, validate_package, ExportEquation};
use crate::paths;
use crate::payload::{build_equation, canonical_json, EquationRequest};
use serde_json::{json, Value};

pub const EXAMPLES_HELP: &str = "\
Write the bundled example documents with Formularly's own equations.

Usage:
  formularly examples [--out DIR] [--list] [--json]

Options:
  --out DIR   directory to write into (default: examples/ beside the application)
  --list      print the example file names without writing
  --json      print the result as JSON
";

pub const EXAMPLES: [(&str, &str, &str); 3] = [
    (
        "Quadratic formula",
        r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}",
        "The two roots of a quadratic equation",
    ),
    (
        "Gaussian integral",
        r"\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}",
        "A classic definite integral",
    ),
    (
        "Pythagorean theorem",
        r"a^2 + b^2 = c^2",
        "Right triangle side lengths",
    ),
];

pub const EXAMPLE_FILES: [&str; 9] = [
    "quadratic-formula.eqe",
    "quadratic-formula.tex",
    "quadratic-formula.svg",
    "quadratic-formula.png",
    "quadratic-formula.docx",
    "equation-samples.docx",
    "equation-samples.pptx",
    "equation-samples.odt",
    "equation-samples.eqe",
];

fn write_file(dir: &std::path::Path, name: &str, data: &[u8], files: &mut Vec<Value>) -> CliResult<()> {
    std::fs::create_dir_all(dir)
        .map_err(|error| CliError::failure(format!("cannot create {}: {error}", dir.display())))?;
    let path = dir.join(name);
    std::fs::write(&path, data)
        .map_err(|error| CliError::failure(format!("cannot write {}: {error}", path.display())))?;
    files.push(json!({ "name": name, "bytes": data.len(), "path": path.to_string_lossy() }));
    Ok(())
}

/// Write the example files into `dir` and return a report.
pub fn write_examples(dir: &std::path::Path) -> CliResult<Value> {
    let engine = Engine::new()?;
    let mut files: Vec<Value> = Vec::new();

    let quadratic = EXAMPLES[0].1;
    let request = EquationRequest {
        latex: Some(quadratic.to_string()),
        title: EXAMPLES[0].0.to_string(),
        description: EXAMPLES[0].2.to_string(),
        numbered: false,
        inline: false,
        source: "editor".to_string(),
        ast: None,
    };
    let built = build_equation(&engine, &request, 24.0, 72, DEFAULT_COLOR)?;
    write_file(dir, "quadratic-formula.tex", quadratic.as_bytes(), &mut files)?;
    let eqe = json!({
        "format": "equation-editor",
        "version": 1,
        "title": EXAMPLES[0].0,
        "description": EXAMPLES[0].2,
        "latex": built.latex,
        "ast": built.ast,
        "rendered": built.metrics.to_json(),
    });
    let eqe_text = format!("{}\n", serde_json::to_string_pretty(&eqe).unwrap_or_default());
    write_file(dir, "quadratic-formula.eqe", eqe_text.as_bytes(), &mut files)?;
    write_file(dir, "quadratic-formula.svg", built.svg.as_bytes(), &mut files)?;
    let png = build_equation(&engine, &request, 24.0, DEFAULT_DPI, DEFAULT_COLOR)?;
    write_file(dir, "quadratic-formula.png", &png.png, &mut files)?;
    let doc_built = build_equation(&engine, &request, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR)?;
    let single_docx = crate::owndocs::build_docx(
        &engine,
        EXAMPLES[0].0,
        EXAMPLES[0].2,
        std::slice::from_ref(&doc_built),
        false,
        DEFAULT_FONT_PT,
        DEFAULT_DPI,
        DEFAULT_COLOR,
    )?;
    validate_package(&single_docx, "docx")?;
    write_file(dir, "quadratic-formula.docx", &single_docx, &mut files)?;

    let mut equations = Vec::new();
    for (title, latex, description) in EXAMPLES {
        let item_request = EquationRequest {
            latex: Some(latex.to_string()),
            title: title.to_string(),
            description: description.to_string(),
            numbered: false,
            inline: false,
            source: "editor".to_string(),
            ast: None,
        };
        let item_built = build_equation(&engine, &item_request, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR)?;
        equations.push(ExportEquation { built: item_built, word_xml: None });
    }
    let built_list: Vec<crate::payload::BuiltEquation> = equations.iter().map(|item| item.built.clone()).collect();
    let docx = crate::owndocs::build_docx(&engine, "Formularly equation samples", "Example equations written with Formularly's own objects", &built_list, false, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR)?;
    validate_package(&docx, "docx")?;
    write_file(dir, "equation-samples.docx", &docx, &mut files)?;
    let pptx = crate::owndocs::build_pptx(&engine, "Formularly equation samples", "Example equations written with Formularly's own objects", &built_list, false, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR)?;
    validate_package(&pptx, "pptx")?;
    write_file(dir, "equation-samples.pptx", &pptx, &mut files)?;
    let odt = build_odt("Formularly equation samples", "Example equations written with Formularly's own objects", &equations)?;
    validate_package(&odt, "odt")?;
    write_file(dir, "equation-samples.odt", &odt, &mut files)?;

    let collection = json!({
        "format": "equation-editor",
        "version": 1,
        "title": "Formularly equation samples",
        "equations": EXAMPLES.iter().map(|(title, latex, description)| json!({
            "title": title, "latex": latex, "description": description
        })).collect::<Vec<_>>(),
    });
    let collection_text = format!("{}\n", serde_json::to_string_pretty(&collection).unwrap_or_default());
    write_file(dir, "equation-samples.eqe", collection_text.as_bytes(), &mut files)?;
    let _ = canonical_json(&json!({}));

    Ok(json!({
        "ok": true,
        "out": dir.to_string_lossy(),
        "files": files,
        "count": files.len(),
    }))
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{EXAMPLES_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("examples", args);
    let out = reader.value(&["--out", "-o"])?;
    let list = reader.flag(&["--list"])?;
    let as_json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    if !positionals.is_empty() {
        return Err(CliError::usage(format!("examples: unexpected argument: {}", positionals[0])));
    }
    reader.finish()?;
    if list {
        if as_json {
            println!("{}", serde_json::to_string_pretty(&json!(EXAMPLE_FILES)).unwrap_or_default());
        } else {
            for name in EXAMPLE_FILES {
                println!("{name}");
            }
        }
        return Ok(0);
    }
    let dir = match out {
        Some(dir) => std::path::PathBuf::from(dir),
        None => paths::repo_dir(None)
            .map(|root| root.join("examples"))
            .unwrap_or_else(|| std::path::PathBuf::from("examples")),
    };
    let report = write_examples(&dir)?;
    if as_json {
        println!("{}", serde_json::to_string_pretty(&report).unwrap_or_default());
    } else {
        println!("Wrote {} example files to {}", report["count"], dir.display());
        for item in report["files"].as_array().cloned().unwrap_or_default() {
            println!(
                "  {:<28} {:>8} bytes",
                item["name"].as_str().unwrap_or(""),
                item["bytes"].as_u64().unwrap_or(0)
            );
        }
    }
    Ok(0)
}
