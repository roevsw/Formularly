//! `formularly inspect` and `formularly validate` — read-only document tools.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::packages::{find_store_part, read_package_file, validate_package};
use serde_json::{json, Value};

pub const INSPECT_HELP: &str = "\
Inspect a document and report its equations.

Usage:
  formularly inspect <file.docx|pptx|odt> [--json]
";

pub const VALIDATE_HELP: &str = "\
Validate a Formularly document package.

Usage:
  formularly validate <file.docx|pptx|odt> [--json]
";

pub fn inspect(input: &str) -> CliResult<Value> {
    let (package, format) = read_package_file(input)?;
    let bytes = std::fs::read(input)
        .map_err(|error| CliError::failure(format!("cannot read {input}: {error}")))?;
    let validation = validate_package(&bytes, &format)?;
    let store = find_store_part(&package);
    let mut report = json!({
        "ok": validation.get("ok").and_then(Value::as_bool).unwrap_or(false),
        "file": input,
        "format": format,
        "bytes": bytes.len(),
        "parts": package.names().len(),
        "custom_xml": store,
        "equations": validation.get("equations").cloned().unwrap_or_else(|| json!(0)),
        "own_equations": validation.get("own_equations").cloned().unwrap_or_else(|| json!([])),
        "omml_count": validation.get("omml_count").cloned().unwrap_or_else(|| json!(0)),
        "media": validation.get("media").cloned().unwrap_or_else(|| json!([])),
        "validation": validation,
    });
    if let Some(object) = report.as_object_mut() {
        object.insert(
            "parts_detail".to_string(),
            json!(package.names()),
        );
    }
    Ok(report)
}

pub fn run_inspect(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{INSPECT_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("inspect", args);
    let _json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let input = positionals
        .first()
        .ok_or_else(|| CliError::usage("inspect: provide a document file"))?;
    let report = inspect(input)?;
    println!(
        "{}",
        serde_json::to_string_pretty(&report).unwrap_or_else(|_| "{}".to_string())
    );
    Ok(0)
}

pub fn run_validate(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{VALIDATE_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("validate", args);
    let _json = reader.flag(&["--json"])?;
    let positionals = reader.positionals()?;
    reader.finish()?;
    let input = positionals
        .first()
        .ok_or_else(|| CliError::usage("validate: provide a document file"))?;
    let (_, format) = read_package_file(input)?;
    let bytes = std::fs::read(input)
        .map_err(|error| CliError::failure(format!("cannot read {input}: {error}")))?;
    let validation = validate_package(&bytes, &format)?;
    println!(
        "{}",
        serde_json::to_string_pretty(&validation).unwrap_or_else(|_| "{}".to_string())
    );
    let ok = validation.get("ok").and_then(Value::as_bool).unwrap_or(false);
    Ok(if ok { 0 } else { 1 })
}
