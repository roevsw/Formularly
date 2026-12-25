//! `formularly selftest` — quick built-in checks of the native application.

use crate::args::{wants_help, ArgReader, CliResult};
use crate::engine::{rasterize_svg, Engine, DEFAULT_COLOR, DEFAULT_DPI, DEFAULT_FONT_PT};
use crate::packages::{
    build_docx, build_odt, build_pptx, png_embedded_payload, validate_package, ExportEquation,
};
use crate::payload::{build_equation, EquationRequest};
use formularly_core::PRODUCT_VERSION;
use serde_json::{json, Value};

pub const SELFTEST_HELP: &str = "\
Run the built-in self-tests.

Usage:
  formularly selftest [--quiet] [--json]
";

struct Checker {
    checks: Vec<(String, bool, String)>,
    json: bool,
}

impl Checker {
    fn check(&mut self, name: &str, ok: bool, detail: &str) {
        if !self.json {
            let marker = if ok { "✓" } else { "✗" };
            if detail.is_empty() {
                println!("{marker} {name}");
            } else {
                println!("{marker} {name} {detail}");
            }
        }
        self.checks.push((name.to_string(), ok, detail.to_string()));
    }
}

pub fn run(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{SELFTEST_HELP}");
        return Ok(0);
    }
    let mut reader = ArgReader::new("selftest", args);
    let json_output = reader.flag(&["--json"])?;
    let _quiet = reader.flag(&["--quiet"])?;
    let positionals = reader.positionals()?;
    if !positionals.is_empty() {
        return Err(crate::args::CliError::usage(format!(
            "selftest: unexpected argument: {}",
            positionals[0]
        )));
    }
    reader.finish()?;
    let mut checker = Checker { checks: Vec::new(), json: json_output };

    checker.check("product version is 0.4.1.0", PRODUCT_VERSION == "0.4.1.0", PRODUCT_VERSION);

    let engine = match Engine::new() {
        Ok(engine) => engine,
        Err(error) => {
            checker.check("maths engine starts", false, &error.message);
            return finish(checker);
        }
    };
    checker.check("maths engine starts", true, "");
    let engine_version = engine.version().unwrap_or_default();
    checker.check(
        "engine reports the product version",
        engine_version == PRODUCT_VERSION,
        &engine_version,
    );

    // Parsing, layout and rendering.
    let ast = engine.parse_latex(r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}");
    match &ast {
        Ok(ast) => {
            let ok = ast.get("type").and_then(Value::as_str) == Some("math")
                && ast.get("children").and_then(Value::as_array).map(|items| !items.is_empty()).unwrap_or(false);
            checker.check("parse LaTeX to an equation AST", ok, "");
        }
        Err(error) => checker.check("parse LaTeX to an equation AST", false, &error.message),
    }
    let parsed = ast.clone().unwrap_or_else(|_| json!({}));
    let rendered = engine.render_svg(&parsed, 24.0, DEFAULT_COLOR);
    match &rendered {
        Ok(rendered) => {
            let ok = rendered.svg.starts_with("<svg") && rendered.svg.contains("<path");
            checker.check(
                "render an equation to SVG",
                ok,
                &format!("{}x{} px", rendered.metrics.width_px, rendered.metrics.height_px),
            );
        }
        Err(error) => checker.check("render an equation to SVG", false, &error.message),
    }

    // Calculator.
    match engine.evaluate("1/3 + 1/6") {
        Ok(value) => {
            let exact = value.get("exact").and_then(Value::as_str).unwrap_or("");
            checker.check("evaluate 1/3 + 1/6 = 1/2", value.get("ok").and_then(Value::as_bool) == Some(true) && exact == "1/2", exact);
        }
        Err(error) => checker.check("evaluate 1/3 + 1/6 = 1/2", false, &error.message),
    }
    match engine.evaluate("x^2 - 5x + 6 = 0") {
        Ok(value) => {
            let exact = value.get("exact").and_then(Value::as_str).unwrap_or("").to_string();
            let ok = value.get("ok").and_then(Value::as_bool) == Some(true)
                && exact.contains('2')
                && exact.contains('3');
            checker.check("solve x^2 - 5x + 6 = 0", ok, &exact);
        }
        Err(error) => checker.check("solve x^2 - 5x + 6 = 0", false, &error.message),
    }

    // Chemistry.
    match engine.chemistry("predictProducts", &json!(["H2 + O2"])) {
        Ok(value) => {
            let equation = value.get("equation").and_then(Value::as_str).unwrap_or("").to_string();
            let ok = value.get("ok").and_then(Value::as_bool) == Some(true) && equation.contains("H2O");
            checker.check("predict the combustion of hydrogen", ok, &equation);
        }
        Err(error) => checker.check("predict the combustion of hydrogen", false, &error.message),
    }
    match engine.chemistry("oxidationStates", &json!(["MnO4-"])) {
        Ok(value) => {
            let mn = value
                .get("oxidationStates")
                .and_then(|states| states.get("Mn"))
                .and_then(Value::as_f64);
            checker.check("assign oxidation states in MnO4-", value.get("ok").and_then(Value::as_bool) == Some(true) && mn == Some(7.0), &format!("{mn:?}"));
        }
        Err(error) => checker.check("assign oxidation states in MnO4-", false, &error.message),
    }

    // Pictures.
    if let Ok(rendered) = &rendered {
        match rasterize_svg(&rendered.svg, 1.0, Some([255, 255, 255, 255])) {
            Ok((png, width, height)) => {
                checker.check(
                    "rasterise an equation to PNG",
                    png.starts_with(b"\x89PNG") && width > 0 && height > 0,
                    &format!("{width}x{height} px, {} bytes", png.len()),
                );
            }
            Err(error) => checker.check("rasterise an equation to PNG", false, &error.message),
        }
    }

    // Documents.
    let request = EquationRequest {
        latex: Some(r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}".to_string()),
        title: "Self test".to_string(),
        description: String::new(),
        numbered: false,
        inline: false,
        source: "editor".to_string(),
        ast: None,
    };
    let built = build_equation(&engine, &request, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR).ok();
    if let Some(built) = &built {
        let png_payload_ok = png_embedded_payload(&built.png)
            .map(|payload| payload.get("format").and_then(Value::as_str) == Some("formularly-equation"))
            .unwrap_or(false);
        checker.check("PNG pictures carry the equation payload", png_payload_ok, &format!("{} bytes", built.png.len()));

        let prepared = vec![ExportEquation { built: built.clone(), word_xml: None }];
        let built_only = vec![built.clone()];
        match crate::owndocs::build_docx(&engine, "Self test", "", &built_only, false, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR) {
            Ok(bytes) => match validate_package(&bytes, "docx") {
                Ok(validation) => {
                    let ok = validation.get("ok").and_then(Value::as_bool) == Some(true);
                    checker.check(
                        "build a valid .docx with own equations",
                        ok,
                        &format!("{} bytes", bytes.len()),
                    );
                }
                Err(error) => checker.check("build a valid .docx with own equations", false, &error.message),
            },
            Err(error) => checker.check("build a valid .docx with own equations", false, &error.message),
        }
        match crate::owndocs::build_pptx(&engine, "Self test", "", &built_only, false, DEFAULT_FONT_PT, DEFAULT_DPI, DEFAULT_COLOR) {
            Ok(bytes) => match validate_package(&bytes, "pptx") {
                Ok(validation) => {
                    let ok = validation.get("ok").and_then(Value::as_bool) == Some(true);
                    checker.check(
                        "build a valid .pptx with own equations",
                        ok,
                        &format!("{} bytes", bytes.len()),
                    );
                }
                Err(error) => checker.check("build a valid .pptx with own equations", false, &error.message),
            },
            Err(error) => checker.check("build a valid .pptx with own equations", false, &error.message),
        }
        match build_odt("Self test", "", &prepared) {
            Ok(bytes) => match validate_package(&bytes, "odt") {
                Ok(validation) => {
                    let ok = validation.get("ok").and_then(Value::as_bool) == Some(true);
                    checker.check(
                        "build a valid .odt with own equations",
                        ok,
                        &format!("{} bytes", bytes.len()),
                    );
                }
                Err(error) => checker.check("build a valid .odt with own equations", false, &error.message),
            },
            Err(error) => checker.check("build a valid .odt with own equations", false, &error.message),
        }
    } else {
        checker.check("build an own equation picture", false, "equation build failed");
    }

    // MCP protocol.
    let mut engine_slot = Some(Engine::new()?);
    let init = crate::mcp::handle_message(
        &mut engine_slot,
        &json!({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}),
    );
    let init_ok = init
        .as_ref()
        .and_then(|value| value.get("result"))
        .map(|result| {
            result.pointer("/serverInfo/name").and_then(Value::as_str) == Some("formularly-mcp")
                && result.get("protocolVersion").and_then(Value::as_str) == Some("2025-06-18")
        })
        .unwrap_or(false);
    checker.check("MCP initialize", init_ok, "");
    let tools_list = crate::mcp::handle_message(&mut engine_slot, &json!({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}));
    let tool_count = tools_list
        .as_ref()
        .and_then(|value| value.pointer("/result/tools"))
        .and_then(Value::as_array)
        .map(Vec::len)
        .unwrap_or(0);
    let expected_tools = crate::mcp::tool_count();
    checker.check(
        "MCP tools/list",
        tool_count == expected_tools && tool_count == 43,
        &format!("{tool_count} tools"),
    );
    let call = crate::mcp::handle_message(
        &mut engine_slot,
        &json!({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "solve_equation", "arguments": {"equation": "x^2 - 5x + 6 = 0"}}}),
    );
    let call_ok = call
        .as_ref()
        .and_then(|value| value.pointer("/result/isError"))
        .and_then(Value::as_bool)
        == Some(false);
    checker.check("MCP tools/call solve_equation", call_ok, "");

    // Conversion round trip between Word equations and own objects.
    let temp = std::env::temp_dir().join(format!(
        "formularly-selftest-{}-{}",
        std::process::id(),
        crate::payload::sha256_hex(&[std::process::id() as u8])[..6].to_string()
    ));
    let _ = std::fs::create_dir_all(&temp);
    if let Some(built) = &built {
        let omml = engine.ast_to_omml(&built.ast, true).unwrap_or_default();
        let legacy = vec![ExportEquation { built: built.clone(), word_xml: Some(omml) }];
        if let Ok(bytes) = build_docx("Legacy", "", &legacy, false) {
            let legacy_path = temp.join("legacy.docx");
            let own_path = temp.join("legacy.own.docx");
            let word_path = temp.join("legacy.word.docx");
            let _ = std::fs::write(&legacy_path, &bytes);
            let to_own = crate::convert::convert_to_own(
                &legacy_path.to_string_lossy(),
                Some(&own_path.to_string_lossy()),
                "drawing",
            );
            let to_own_ok = to_own
                .as_ref()
                .map(|value| {
                    value.get("converted").and_then(Value::as_u64) == Some(1)
                        && value.pointer("/validation/omml_count").and_then(Value::as_u64) == Some(0)
                        && value.pointer("/validation/ok").and_then(Value::as_bool) == Some(true)
                })
                .unwrap_or(false);
            checker.check("convert a Word equation to an own object", to_own_ok, "");
            let to_word = crate::convert::convert_to_word(
                &own_path.to_string_lossy(),
                Some(&word_path.to_string_lossy()),
            );
            let to_word_ok = to_word
                .as_ref()
                .map(|value| {
                    value.get("converted").and_then(Value::as_u64) == Some(1)
                        && value.pointer("/validation/omml_count").and_then(Value::as_u64).unwrap_or(0) >= 1
                        && value.pointer("/validation/ok").and_then(Value::as_bool) == Some(true)
                })
                .unwrap_or(false);
            checker.check("convert an own object back to a Word equation", to_word_ok, "");
        } else {
            checker.check("convert a Word equation to an own object", false, "legacy document build failed");
        }
    }
    let _ = std::fs::remove_dir_all(&temp);
    finish(checker)
}

fn finish(checker: Checker) -> CliResult<i32> {
    let total = checker.checks.len();
    let passed = checker.checks.iter().filter(|(_, ok, _)| *ok).count();
    if checker.json {
        let items: Vec<Value> = checker
            .checks
            .iter()
            .map(|(name, ok, detail)| json!({ "name": name, "ok": ok, "detail": detail }))
            .collect();
        println!(
            "{}",
            serde_json::to_string_pretty(&json!({
                "ok": passed == total,
                "passed": passed,
                "total": total,
                "checks": items
            }))
            .unwrap_or_else(|_| "{}".to_string())
        );
    } else {
        println!();
        println!("{passed}/{total} checks passed");
    }
    Ok(if passed == total { 0 } else { 1 })
}
